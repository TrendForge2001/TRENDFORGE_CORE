"""Complete saved baskets can submit only guarded, fresh paper entries."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from services import basket_paper_handoff, basket_paper_plan
from services.approved_paper_plan import advance
from services.ema_pivot_basket import save_batch, saved_basket
from services.paper_trading_runtime import PaperTradingRuntime
from services.streak_scans import IST, _expected_bar
from tests.test_pc_paper_account_policy import book as book

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=IST)
LEVELS = {"P": 99, "S1": 95, "S2": 94, "S3": 87, "R1": 113, "R2": 122, "R3": 136}


def queue(book, *, paper=True, candle_at=None):
    scope = {
        "count": 2,
        "universe": "NIFTY 500",
        "basket_policy_version": basket_paper_plan.VERSION,
        "candle_at": candle_at or _expected_bar(NOW, "1d").date().isoformat(),
        "paper_requested_at": (NOW - timedelta(minutes=10)).isoformat()
        if paper
        else None,
    }
    before = saved_basket(book.db)
    record = save_batch(
        book.db,
        before,
        "RUN",
        scope,
        0,
        [
            {
                "symbol": "CANDIDATE",
                "status": "candidate",
                "first_target_r": 2.6,
                "pivot": 99,
                "signal_evidence": {
                    "previous": {"close": 98, "RSI_WILDER_14": 58},
                    "row": {
                        "open": 98,
                        "low": 98,
                        "close": 100.2,
                        "volume": 160,
                        "EMA_20": 99.5,
                        "EMA_50": 98,
                        "RSI_WILDER_14": 60,
                        "RSI_SMA_5": 55,
                        "VOL_SMA_20_PREV": 100,
                        "NET_VOLUME": 160,
                        "NET_VOLUME_SUM_5": 210,
                        **{f"FIB_YEAR_{key}": value for key, value in LEVELS.items()},
                        **{f"FIB_MONTH_{key}": value for key, value in LEVELS.items()},
                    },
                },
            }
        ],
    )
    assert not record.get("paper")
    save_batch(book.db, record, "RUN", scope, 1, [{"symbol": "WAIT", "status": "wait"}])


def test_handoff_opens_qualifying_paper_position_once_and_restores_exits(
    book, monkeypatch
):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    monkeypatch.setattr(basket_paper_handoff, "nifty_regime_blocker", lambda *_: None)
    repo = StrategyRuntimeStateRepository(db=book.db)
    queue(book)
    assert basket_paper_handoff.status(repo, None)["candidate_count"] == 1

    def get_quotes(symbols, *, now):
        assert symbols == ["NSE:CANDIDATE"]
        return {symbols[0]: {"last_price": 100, "timestamp": now.isoformat()}}, {}

    for _ in range(2):
        basket_paper_handoff.deliver(
            repo,
            book.auto,
            SimpleNamespace(prices_with_failures=get_quotes),
            now=NOW,
            stopped_at=None,
            guard=lambda _: True,
            scanner=None,
        )
    result = basket_paper_handoff.status(repo, None)
    assert result["status"] == "executed", str(result)
    assert result["opened_symbols"] == ["CANDIDATE"]
    assert book.repository.count() == 1
    paper = book.paper.runtime
    before = paper.portfolio.positions["CANDIDATE"].quantity
    paper.monitor({"CANDIDATE": 113}, now=NOW)
    assert paper.portfolio.positions["CANDIDATE"].quantity == before - before // 2
    restarted = PaperTradingRuntime(trades=book.repository)
    assert restarted.restore_open() == 1
    position = restarted.portfolio.positions["CANDIDATE"]
    assert position.strategy_id == basket_paper_plan.ACTIVE_STRATEGY_ID
    assert position.paper_plan["partial_taken"]
    assert position.stoploss == pytest.approx(position.average_price * 1.003)
    prior = pd.Series({"close": 100})
    candle = pd.Series(
        {
            "open": 95,
            "close": 90,
            "high": 99,
            "volume": 300,
            "VOL_SMA_20_PREV": 100,
            "EMA_20": 99,
            "RSI_WILDER_14": 40,
        },
        name=pd.Timestamp(NOW).normalize(),
    )
    assert (
        advance(restarted, "CANDIDATE", prior, candle) == "NET_VOLUME_DISTRIBUTION_EXIT"
    )


def test_opt_in_is_stored_by_the_private_scan_endpoint(book, monkeypatch):
    import secrets

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api import workbench_router
    from services import ema_pivot_basket

    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    key = secrets.token_urlsafe(36)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", key)
    monkeypatch.setattr(workbench_router, "_stock_list_catalog", lambda: None)
    monkeypatch.setattr(
        ema_pivot_basket, "snapshot", lambda _: ({"ABC": "Example"}, "a" * 64, False)
    )
    monkeypatch.setattr(
        ema_pivot_basket,
        "scan_batch",
        lambda *_args, **_kwargs: [
            {
                "symbol": "ABC",
                "status": "candidate",
                "pivot": 99,
                "pivot_levels": LEVELS,
                "first_target_r": 2.6,
            }
        ],
    )
    app = FastAPI()
    app.include_router(
        workbench_router.workbench_router(
            lambda: SimpleNamespace(repository=SimpleNamespace(db=book.db))
        )
    )
    path = "/workbench/ema-pivot-basket"
    params = {
        "revision": "a" * 64,
        "candle_at": "2026-12-01",
        "offset": 0,
        "run_id": "12345678-aaaa-bbbb-cccc-123456789abc",
        "send_to_paper": True,
    }
    with TestClient(app) as client:
        assert client.post(path, params=params).status_code == 401
        response = client.post(
            path, params=params, headers={"X-TrendForge-Admin-Key": key}
        )
    assert response.status_code == 200
    saved = saved_basket(book.db)["paper"]
    assert saved["scope"]["paper_requested_at"]
    assert [row["symbol"] for row in saved["rows"]] == ["ABC"]
    assert book.repository.count() == 0


@pytest.mark.parametrize(
    "state",
    [
        "scan_only",
        "expired",
        "cancelled",
        "invalid_price",
        "unavailable_quote",
        "cheap",
    ],
)
def test_paper_handoff_rejects_non_executable_scans(book, monkeypatch, state):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    monkeypatch.setattr(basket_paper_handoff, "nifty_regime_blocker", lambda *_: None)
    repo = StrategyRuntimeStateRepository(db=book.db)
    queue(
        book,
        paper=state != "scan_only",
        candle_at="2026-01-01" if state == "expired" else None,
    )

    def get_quotes(symbols, *, now):
        assert state in {"invalid_price", "unavailable_quote", "cheap"}
        return (
            {
                symbols[0]: {
                    "last_price": 136 if state == "invalid_price" else 99.95,
                    "timestamp": now.isoformat(),
                }
            }
            if state != "unavailable_quote"
            else {},
            {},
        )

    stop = NOW if state == "cancelled" else None
    basket_paper_handoff.deliver(
        repo,
        book.auto,
        SimpleNamespace(prices_with_failures=get_quotes),
        now=NOW,
        stopped_at=stop,
        guard=lambda _: True,
        scanner=None,
    )
    assert book.repository.count() == 0
    outcome = basket_paper_handoff.status(repo, stop)
    assert (
        outcome["status"]
        == {
            "scan_only": "idle",
            "expired": "signal_expired",
            "cancelled": "cancelled",
            "invalid_price": "no_entries",
            "unavailable_quote": "no_entries",
            "cheap": "no_entries",
        }[state]
    )

    if state == "cheap":
        assert outcome["rejections"][0]["reasons"] == ["entry_below_100_inr"]


@pytest.mark.parametrize(
    ("close", "rsi", "fresh", "reason"),
    [
        (101, 49, True, None),
        (100, 49, True, "nifty_50_below_or_at_ema50"),
        (101, 48, True, "nifty_50_rsi_not_above_48"),
        (101, 49, False, "nifty_50_completed_candles_unavailable"),
    ],
)
def test_basket_requires_current_nifty_regime(monkeypatch, close, rsi, fresh, reason):
    end = _expected_bar(NOW, "1d") - pd.Timedelta(days=int(not fresh))
    bars = pd.DataFrame(index=pd.date_range(end=end, periods=50))
    monkeypatch.setattr(basket_paper_handoff, "_bars", lambda *_: bars)
    monkeypatch.setattr(
        basket_paper_handoff,
        "add_indicators",
        lambda _: pd.DataFrame([{"close": close, "EMA_50": 100, "RSI_WILDER_14": rsi}]),
    )
    scanner = SimpleNamespace(
        market_data=SimpleNamespace(candles=lambda *a, **kw: bars)
    )
    assert basket_paper_handoff.nifty_regime_blocker(scanner, NOW) == reason
