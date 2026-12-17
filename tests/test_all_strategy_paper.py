"""Owner-enabled six-strategy paper book retains native exits and shared capital."""

from types import SimpleNamespace

import pandas as pd
import pytest

from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from scanner import expansion_setups as rules
from scanner.paper_scope import ALL_IDS, EXPANSION_IDS, NET_VOLUME_IDS
from scanner.strategy_registry import list_strategies
from scanner.strategy_scope import require_entry_scope
from services import basket_paper_handoff
from services import basket_paper_plan as plans
from services.ema_pivot_basket import evaluate, save_batch
from services.paper_trading_runtime import PaperTradingRuntime
from services.streak_scans import _expected_bar
from tests.test_basket_paper_handoff import NOW
from tests.test_pc_paper_account_policy import book as book
from tests.test_saved_strategy_automation import build


def evidence(key):
    prior = {
        "RSI_WILDER_14": 40,
        "MACD": 0,
        "MACD_SIGNAL": 1,
        "close": 109,
        "PRIOR_HIGH_20": 110,
    }
    row = dict(
        open=109.5,
        high=112,
        low=109,
        close=111,
        volume=120,
        EMA_20=110,
        EMA_50=108,
        ADX=25,
        ATR=3,
        RSI_WILDER_14=52,
        MACD=2,
        MACD_SIGNAL=1,
        VOL_SMA_20_PREV=100,
        PRIOR_LOW_20=106,
        PRIOR_HIGH_20=110,
        HAMMER=True,
        BULLISH_ENGULFING=False,
        FIB_MONTH_S1=109,
        FIB_MONTH_P=115,
        FIB_MONTH_R1=125,
    )
    if key == rules.DONCHIAN:
        row["RSI_WILDER_14"] = 55
    if key == rules.PIVOT:
        row.update(RSI_WILDER_14=44, low=108)
    return dict(strategy_id=key, previous=prior, row=row)


def test_owner_scope_enables_only_six_current_strategies(monkeypatch):
    monkeypatch.delenv("TRENDFORGE_PAPER_ALL_STRATEGIES", raising=False)
    assert {
        r["strategy_id"] for r in list_strategies() if r["paper_eligible"]
    } == NET_VOLUME_IDS
    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    assert {
        r["strategy_id"] for r in list_strategies() if r["paper_eligible"]
    } == ALL_IDS
    for key in EXPANSION_IDS:
        require_entry_scope(key, mode="swing")
    with pytest.raises(ValueError):
        require_entry_scope("tf_swing_ema20_50_rsi_volume", mode="swing")


@pytest.mark.parametrize("key", sorted(EXPANSION_IDS))
def test_native_entry_plan_recomputed_at_actual_fill_and_no_foreign_exit(key):
    data = evidence(key)
    plan = plans.plan_at_fill(
        dict(policy_version=plans.EXPANSION_VERSION, signal_evidence=data), 112
    )
    expected = rules.plan(data["row"], key, 112, 0.05)
    assert plan["stoploss"] == expected["stoploss"]
    assert plan["target2"] == expected["target2"]
    assert plan["fixed_allocation"] == 50000
    assert not plan["partial_exits"]
    assert plans.closed_exit({}, {"close": 1}, plan) is None


def test_all_scope_configures_six_and_queues_one_combined_scan(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    monkeypatch.setenv("TRENDFORGE_PAPER_STRATEGY_IDS", ",".join(sorted(ALL_IDS)))
    env = build()
    configured = env.service.configure(True, strategy_ids=sorted(ALL_IDS))
    assert set(configured["target_strategy_ids"]) == ALL_IDS
    queued = []
    env.service.basket_worker = SimpleNamespace(
        status=lambda: {"status": "idle"}, queue=lambda *args: queued.append(args)
    )
    monkeypatch.setattr("services.ema_pivot_basket.saved_basket", lambda _: {})
    env.repo.db = None
    env.service._queue_net_volume()
    assert len(queued) == 1 and queued[0][2] == "all"


def test_one_symbol_evaluates_all_strategies_without_refetching_history(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    bars = pd.DataFrame(
        dict(open=100, high=102, low=98, close=101, volume=1000),
        index=pd.bdate_range("2024-01-01", "2026-12-01", tz="Asia/Kolkata"),
    )
    result = evaluate(bars, strategy_id="all")
    assert {r["strategy_id"] for r in result["strategy_evaluations"]} == ALL_IDS
    assert len(result["strategy_evaluations"]) == 6


def test_four_strategy_candidates_share_two_fixed_positions_and_restore(
    book, monkeypatch
):
    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    monkeypatch.setattr(
        basket_paper_handoff,
        "nifty_regime_blocker",
        lambda *_: pytest.fail("Net Volume regime gate leaked into another strategy"),
    )
    scope = dict(
        strategy_id="all",
        count=4,
        universe="NIFTY 500",
        basket_policy_version=plans.scope_version(),
        candle_at=_expected_bar(NOW, "1d").date().isoformat(),
        paper_requested_at=NOW.isoformat(),
    )
    rows = []
    for i, key in enumerate(sorted(EXPANSION_IDS)):
        data = evidence(key)
        rows.append(
            dict(
                symbol=f"TEST{i}",
                strategy_id=key,
                status="candidate",
                signal_evidence=data,
                first_target_r=rules.plan(data["row"], key, 111, 0.05)["reward_risk"],
            )
        )
    save_batch(book.db, {}, "all-strategies", scope, 0, rows)
    failures = []
    original_open = book.paper.open

    def capture_open(*args, **kwargs):
        try:
            return original_open(*args, **kwargs)
        except Exception as error:
            failures.append(str(error))
            raise

    monkeypatch.setattr(book.paper, "open", capture_open)
    repo = StrategyRuntimeStateRepository(db=book.db)
    quotes = SimpleNamespace(
        prices_with_failures=lambda symbols, **kw: (
            {s: {"last_price": 112, "timestamp": NOW.isoformat()} for s in symbols},
            {},
        )
    )
    basket_paper_handoff.deliver(
        repo,
        book.auto,
        quotes,
        now=NOW,
        stopped_at=None,
        guard=lambda _: True,
        scanner=None,
    )
    positions = book.paper.runtime.portfolio.positions
    assert len(positions) == 2, failures
    assert len({p.strategy_id for p in positions.values()}) == 2
    for p in positions.values():
        assert p.quantity * p.average_price <= 50000
        assert p.paper_plan["policy_version"] == plans.EXPANSION_VERSION
    monkeypatch.delenv("TRENDFORGE_PAPER_ALL_STRATEGIES")
    restored = PaperTradingRuntime(trades=book.repository)
    assert restored.restore_open() == 2
    assert set(restored.portfolio.positions) == set(positions)


@pytest.mark.parametrize("key", sorted(EXPANSION_IDS))
def test_each_expansion_strategy_can_open_through_real_shared_admission(
    book, monkeypatch, key
):
    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    data = evidence(key)
    scope = dict(
        strategy_id=key,
        count=1,
        universe="NIFTY 500",
        basket_policy_version=plans.scope_version(),
        candle_at=_expected_bar(NOW, "1d").date().isoformat(),
        paper_requested_at=NOW.isoformat(),
    )
    candidate = dict(
        symbol="SINGLE",
        strategy_id=key,
        status="candidate",
        signal_evidence=data,
        first_target_r=rules.plan(data["row"], key, 111, 0.05)["reward_risk"],
    )
    save_batch(book.db, {}, "single-strategy", scope, 0, [candidate])
    repo = StrategyRuntimeStateRepository(db=book.db)
    quotes = SimpleNamespace(
        prices_with_failures=lambda symbols, **kw: (
            {s: {"last_price": 112, "timestamp": NOW.isoformat()} for s in symbols},
            {},
        )
    )
    basket_paper_handoff.deliver(
        repo,
        book.auto,
        quotes,
        now=NOW,
        stopped_at=None,
        guard=lambda _: True,
        scanner=None,
    )
    position = book.paper.runtime.portfolio.positions["SINGLE"]
    assert position.strategy_id == key
    assert position.quantity * position.average_price <= 50000
    assert position.quantity * position.average_price > 49000
    book.paper.monitor({"SINGLE": position.stoploss - 1}, now=NOW)
    assert "SINGLE" not in book.paper.runtime.portfolio.positions
