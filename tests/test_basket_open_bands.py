"""Reproduce the owner's below-S1 and above-R1 screenshots through real fills."""

from types import SimpleNamespace

import pandas as pd
import pytest

from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from services import basket_paper_handoff as handoff
from services import basket_paper_plan as rules
from services import ema_pivot_basket as basket
from services.ema_pivot_basket import save_batch
from tests.test_basket_paper_handoff import NOW
from tests.test_pc_paper_account_policy import book as book

BRITANNIA = dict(
    S3=3794.33, S2=4493.39, S1=4925.27, P=5624.33, R1=6323.39, R2=6755.27, R3=7454.33
)
SUNFLAG = dict(
    S3=137.71, S2=185.70, S1=215.35, P=263.34, R1=311.33, R2=340.98, R3=388.97
)


@pytest.mark.parametrize(
    "symbol,price,levels",
    [("BRITANNIA", 4917, BRITANNIA), ("SUNFLAG", 386.15, SUNFLAG)],
)
def test_core_filters_accept_both_screenshot_price_regions(
    monkeypatch, symbol, price, levels
):
    bars = pd.DataFrame(
        dict(
            open=price * 0.999,
            high=price * 1.001,
            low=price * 0.998,
            close=price * 0.995,
            volume=100,
        ),
        index=pd.date_range("2026-08-01", periods=100),
    )
    bars.loc[bars.index[-1], ["close", "volume"]] = [price, 200]
    monkeypatch.setattr(basket, "annual_levels", lambda _: {2026: levels})
    monkeypatch.setattr(
        basket, "wilder_rsi14", lambda _: pd.Series(55, index=bars.index)
    )
    result = basket.evaluate(bars)
    assert result["status"] == "candidate", (symbol, result)
    assert result["exit"] > price and result["stop_reference"] < price
    if symbol == "BRITANNIA":
        # The tiny S1 target cannot pay costs; P is the next viable target.
        assert result["target_name"] == "P"
        assert result["final_target_name"] == "R1"
    else:
        assert result["target_name"] == "R3"
        assert result["second_exit"] is None


def test_both_screenshot_stocks_fill_and_single_r3_exits_all_shares(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    repo = StrategyRuntimeStateRepository(db=book.db)
    scope = dict(
        count=2,
        candle_at="2026-12-01",
        paper_requested_at=NOW.isoformat(),
        basket_policy_version=rules.VERSION,
    )
    rows = [
        dict(
            symbol=symbol,
            status="candidate",
            first_target_r=1,
            pivot=levels["S2"],
            pivot_levels=levels,
        )
        for symbol, levels in (("BRITANNIA", BRITANNIA), ("SUNFLAG", SUNFLAG))
    ]
    save_batch(book.db, {}, "open-bands", scope, 0, rows)
    prices = {"NSE:BRITANNIA": 4917, "NSE:SUNFLAG": 386.15}
    quotes = SimpleNamespace(
        prices_with_failures=lambda instruments, **kwargs: (
            {
                name: dict(last_price=prices[name], timestamp=NOW.isoformat())
                for name in instruments
            },
            {},
        )
    )
    handoff.deliver(
        repo, book.auto, quotes, now=NOW, stopped_at=None, guard=lambda _: True
    )
    assert handoff.status(repo, None)["opened_count"] == 2
    positions = book.paper.runtime.portfolio.positions
    assert positions["BRITANNIA"].paper_plan["partial_target"] == BRITANNIA["P"]
    assert positions["SUNFLAG"].paper_plan["partial_target"] is None
    assert not positions["SUNFLAG"].paper_plan["annual"]
    book.paper.monitor({"SUNFLAG": 389}, now=NOW)
    assert "SUNFLAG" not in positions
    assert "BRITANNIA" in positions


def test_old_v2_positions_keep_original_s1_r1_rules():
    source = dict(policy_version=rules.S1_VERSION, pivot_levels=SUNFLAG)
    with pytest.raises(ValueError, match="below R1"):
        rules.plan_at_fill(source, 386.15)
    old = rules.plan_at_fill(source, 250)
    assert old["policy_version"] == rules.S1_VERSION
    assert old["partial_target"] == SUNFLAG["P"]


def test_missing_protection_or_profit_level_fails_with_specific_reason():
    with pytest.raises(ValueError, match="S2/S3 stop below"):
        rules.plan_at_fill({"pivot_levels": SUNFLAG}, 100)
    with pytest.raises(ValueError, match="profit target above"):
        rules.plan_at_fill({"pivot_levels": SUNFLAG}, 400)
