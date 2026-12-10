"""Fixed paper allocations, unlimited daily turnover and identity-bound exits."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin_auth import require_admin_api_key
from api.paper_automation_router import paper_automation_router
from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from services import basket_paper_handoff as handoff
from services import basket_paper_plan as plans
from services.ema_pivot_basket import save_batch, saved_basket
from services.paper_manual_exit import PaperPositionChanged, close_position
from services.paper_trading_runtime import PaperTradingRuntime
from tests.test_basket_paper_handoff import NOW, queue
from tests.test_pc_paper_account_policy import book as book


def quote_source(price=101):
    return SimpleNamespace(
        prices=lambda symbols, **kwargs: {
            s: {"last_price": price, "timestamp": NOW.isoformat()} for s in symbols
        }
    )


def test_fixed_allocations_allow_more_than_six_entries_and_refill_freed_slots(
    book, monkeypatch
):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    monkeypatch.setattr(handoff, "nifty_regime_blocker", lambda *_: None)
    book.auto.risk_per_trade_percent = 0.1
    assert book.auto.max_daily_entries == 0
    queue(book)
    source = saved_basket(book.db)["paper"]
    template = source["rows"][0]
    names = [f"STOCK{i}" for i in range(9)]
    rows = [{**deepcopy(template), "symbol": name} for name in names]
    scope = {**source["scope"], "count": len(rows)}
    save_batch(book.db, saved_basket(book.db), "FIXED", scope, 0, rows)
    repo = StrategyRuntimeStateRepository(db=book.db)
    quotes = SimpleNamespace(
        prices_with_failures=lambda symbols, **kw: (
            {s: {"last_price": 100, "timestamp": NOW.isoformat()} for s in symbols},
            {},
        )
    )

    def deliver():
        handoff.deliver(
            repo,
            book.auto,
            quotes,
            now=NOW,
            stopped_at=None,
            guard=lambda _: True,
            scanner=None,
        )

    deliver()
    assert len(book.paper.runtime.portfolio.positions) == 2
    for _ in range(6):
        symbol = next(iter(book.paper.runtime.portfolio.positions))
        trade_id = book.paper.runtime._trade_ids[symbol]
        close_position(
            book.paper, quote_source(), symbol=symbol, trade_id=trade_id, now=NOW
        )
        deliver()
        assert len(book.paper.runtime.portfolio.positions) == 2
    assert book.repository.entries_for_date(NOW.date().isoformat()) == 8
    for position in book.paper.runtime.portfolio.positions.values():
        assert position.quantity > 450  # Not reduced by the former 0.1% risk cap.
        fees = position.paper_plan["execution_economics"]["entry_fee_per_share"]
        assert 49_800 < position.quantity * (position.average_price + fees) <= 50_000
    assert handoff.status(repo, None)["opened_count"] == 8


def test_manual_exit_works_when_entries_are_stopped_and_rejects_a_late_click(book):
    book.paper.open(
        SimpleNamespace(
            symbol="TCS", side="BUY", quantity=1, price=100, stoploss=90, target2=120
        ),
        now=NOW,
    )
    trade_id = book.paper.runtime._trade_ids["TCS"]
    book.paper.set_runtime_kill_switch(True)
    close_position(book.paper, quote_source(), symbol="TCS", trade_id=trade_id, now=NOW)
    assert not book.paper.runtime.portfolio.positions
    assert (
        dict(book.repository.closed_trades()[0])["exit_signal"] == "MANUAL_PAPER_EXIT"
    )
    with pytest.raises(PaperPositionChanged):
        close_position(
            book.paper, quote_source(), symbol="TCS", trade_id=trade_id, now=NOW
        )


def test_manual_exit_does_not_close_replacement_position_after_quote_io(book):
    def open_book():
        book.paper.runtime.open(
            SimpleNamespace(
                symbol="TCS",
                side="BUY",
                quantity=1,
                price=100,
                stoploss=90,
                target2=120,
            ),
            now=NOW,
        )

    open_book()
    trade_id = book.paper.runtime._trade_ids["TCS"]

    def late_quote(*args, **kwargs):
        book.paper.close_strategy_exit(
            "TCS", 101, exit_signal="MANUAL_PAPER_EXIT", now=NOW
        )
        open_book()
        return quote_source().prices(["NSE:TCS"])

    with pytest.raises(PaperPositionChanged):
        close_position(
            book.paper,
            SimpleNamespace(prices=late_quote),
            symbol="TCS",
            trade_id=trade_id,
            now=NOW,
        )
    assert book.paper.runtime._trade_ids["TCS"] != trade_id


def test_close_endpoint_is_admin_only_and_forbids_client_prices(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "a" * 40)
    owner = SimpleNamespace(quotes=quote_source(), _now=lambda: NOW)
    app = FastAPI()
    app.include_router(
        paper_automation_router(
            automation_getter=lambda: owner, paper_getter=lambda: book.paper
        )
    )
    client = TestClient(app)
    assert (
        client.post(
            "/paper/positions/close", json={"symbol": "TCS", "trade_id": 1}
        ).status_code
        == 401
    )
    app.dependency_overrides[require_admin_api_key] = lambda: None
    assert (
        client.post(
            "/paper/positions/close",
            json={"symbol": "TCS", "trade_id": 1, "price": 123},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/paper/positions/close", json={"symbol": "TCS", "trade_id": 1}
        ).status_code
        == 409
    )


def test_v6_net_volume_positions_keep_identity_and_stops_after_upgrade(book):
    queue(book)
    row = saved_basket(book.db)["paper"]["rows"][0]
    plan = plans.plan_at_fill(
        {
            "policy_version": plans.NET_VOLUME_V6,
            "signal_evidence": row["signal_evidence"],
        },
        100,
    )
    book.paper.runtime.open(
        SimpleNamespace(
            symbol="OLD",
            side="BUY",
            quantity=2,
            price=100,
            stoploss=plan["stoploss"],
            target2=plan["target2"],
            strategy_id=plans.ACTIVE_STRATEGY_ID,
            trade_mode="swing",
            paper_plan=plan,
            restoring=True,
        ),
        now=NOW,
    )
    restored = PaperTradingRuntime(trades=book.repository)
    assert restored.restore_open() == 1
    assert restored.portfolio.positions["OLD"].strategy_id == plans.ACTIVE_STRATEGY_ID
    assert restored.portfolio.positions["OLD"].paper_plan[
        "post_partial_stop"
    ] == pytest.approx(100.3)


def test_fixed_allocation_is_not_silently_reduced_when_cash_is_insufficient(
    book, monkeypatch
):
    from services.approved_admission import evaluate

    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    queue(book)
    row = saved_basket(book.db)["paper"]["rows"][0]
    plan = plans.plan_at_fill(
        {"policy_version": plans.VERSION, "signal_evidence": row["signal_evidence"]},
        100,
    )
    # An older position already uses 60,000, leaving less than one fixed lot.
    book.paper.runtime.open(
        SimpleNamespace(
            symbol="HELD", side="BUY", quantity=600, price=100, stoploss=90, target2=120
        ),
        now=NOW,
    )
    result = evaluate(
        book.auto,
        {
            "symbol": "NEW",
            "strategy_id": plans.ACTIVE_STRATEGY_ID,
            "technical_mode": "swing",
            "execution_eligible": True,
            "paper_plan": plan,
            "signal": {
                "signal": "BUY",
                "overall_score": 100,
                "confidence": 100,
                "entry": 100,
                "stoploss": plan["stoploss"],
                "target2": plan["target2"],
            },
        },
        now=NOW,
    )
    assert not result["approved"]
    assert "insufficient_capital_for_fixed_allocation" in result["reasons"]


def test_quote_failure_never_falls_back_to_old_ltp_for_manual_exit(book):
    book.paper.runtime.open(
        SimpleNamespace(
            symbol="TCS", side="BUY", quantity=1, price=100, stoploss=90, target2=120
        ),
        now=NOW,
    )
    trade_id = book.paper.runtime._trade_ids["TCS"]

    def unavailable(*args, **kwargs):
        raise ValueError("No fresh quote")

    with pytest.raises(ValueError, match="No fresh quote"):
        close_position(
            book.paper,
            SimpleNamespace(prices=unavailable),
            symbol="TCS",
            trade_id=trade_id,
            now=NOW,
        )
    assert book.paper.runtime._trade_ids["TCS"] == trade_id
    assert not book.repository.closed_trades()
