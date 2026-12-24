"""Yearly weekly entries, frozen legacy exits and matched-account comparisons."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backtest.netvol_pivot_engine import NetVolumePivotBacktestEngine
from scanner import positional_core as core
from scanner import positional_risk as risk
from services import approved_paper_plan
from services.paper_admission_policy import admit, capture
from services.positional_core_campaign import review, submit_comparisons
from services.positional_paper_plan import at_fill
from tests.test_pc_paper_account_policy import book as book
from tests.test_positional_risk_controls import NOW, state
from tests.test_selected_positional_paper import weekly_evidence


def enable(monkeypatch):
    for key in ("PAPER", "RISK", "CORE"):
        monkeypatch.setenv(f"TRENDFORGE_POSITIONAL_{key}_ENABLED", "true")


def test_registry_exposes_only_weekly_yearly_netvol():
    env = {
        **os.environ,
        **{
            f"TRENDFORGE_POSITIONAL_{key}_ENABLED": "true"
            for key in ("PAPER", "RISK", "CORE")
        },
    }
    code = """
from scanner.strategy_registry import REGISTRY_VERSION, get_strategy
from scanner.strategy_horizons import horizon_strategy
from scanner.positional_paper import PROFILES, NETVOL
assert REGISTRY_VERSION == "strategy-v24-positional-core"
s = get_strategy(NETVOL)
assert s["modes"] == ("positional",) or s["modes"] == ["positional"]
assert s["intervals"] == ("1wk",) or s["intervals"] == ["1wk"]
assert PROFILES[NETVOL]["pivot_period"] == "YEAR"
assert horizon_strategy("long_term", NETVOL)["interval"] == "1wk"
try:
    horizon_strategy("short_term", NETVOL)
except (ValueError, KeyError):
    pass
else:
    raise AssertionError("daily route accepted")
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_yearly_core_plan_does_not_change_old_monthly_exit_lineage(monkeypatch):
    enable(monkeypatch)
    evidence = weekly_evidence()
    legacy = at_fill({**evidence, "execution_profile": risk.PROFILE_VERSION}, 112)
    yearly = {
        k.replace("FIB_MONTH_", "FIB_YEAR_"): v for k, v in evidence["row"].items()
    }
    yearly["FIB_YEAR_R1"] = 135
    new = at_fill(
        {
            **evidence,
            "execution_profile": core.PROFILE_VERSION,
            "row": yearly,
            "previous": {**yearly, "close": 107, "RSI_WILDER_14": 58},
        },
        112,
    )
    assert legacy["partial_target"] == 130
    assert new["partial_target"] == 135
    assert new["risk_policy_version"] == core.VERSION
    assert new["position_sizing"] == "risk"
    assert new["post_partial_stop"] == pytest.approx(112 * 1.003)
    assert new["stoploss"] == legacy["stoploss"]
    for plan in (legacy, new):
        assert (
            approved_paper_plan.validate(
                core.NETVOL,
                plan,
                entry=112,
                stop=plan["stoploss"],
                target=140,
                mode="positional",
                restoring=True,
            )
            == plan
        )


@pytest.mark.parametrize(
    "key,maximum", [(core.PRIMARY, 2000), (core.MEDIUM, 500), (core.NETVOL, 500)]
)
def test_core_sizing_caps_are_per_strategy_and_include_costs(
    book, monkeypatch, key, maximum
):
    enable(monkeypatch)
    plan = at_fill(
        {**weekly_evidence(), "execution_profile": risk.PROFILE_VERSION}, 112
    )
    plan = risk.apply(
        {
            **plan,
            "strategy_id": key,
            "entry": 100,
            "stoploss": 90,
            "partial_target": 125,
            "target2": 140,
        },
        version=core.VERSION,
    )
    policy = {
        **capture(book.auto),
        "risk_per_trade_percent": 2.0,
        "staged_risk_percent": 0.5,
    }
    decision = admit(
        policy, plan=plan, score=100, confidence=100, now=NOW, state=state()
    )
    assert decision["approved"], decision["reasons"]
    assert 0 < decision["planned_initial_risk"] <= maximum
    assert decision["allocation_budget"] <= 33300
    if key == core.PRIMARY:
        assert decision["planned_initial_risk"] > 1500
    assert plan["stoploss"] == 90


def test_core_engine_rejects_fixed_allocation_daily_and_missing_risk():
    engine = NetVolumePivotBacktestEngine(core_profile=True)
    for kwargs in (
        {"allocation_per_trade": 50000},
        {"risk_fraction": None},
        {"risk_fraction": 0.03},
        {"move_stop_after_partial": False},
    ):
        with pytest.raises(ValueError):
            engine.run({}, **kwargs)
    with pytest.raises(ValueError, match="Daily Net Volume"):
        engine.validate(core.NETVOL, "swing", "1d", {})


def test_source_review_reconciles_partial_legs_without_inventing_shared_return():
    source = {
        "status": "completed",
        "kind": "backtest",
        "strategy_id": core.PRIMARY,
        "request": {},
        "report": {
            "metrics": {"net_profit": 70, "total_trades": 2},
            "parameters": {"initial_capital": 100000},
            "rows": [
                {"symbol": "A", "entry_at": "2026-01-01", "net_pnl": 80},
                {"symbol": "A", "entry_at": "2026-01-01", "net_pnl": 20},
                {"symbol": "B", "entry_at": "2026-01-02", "net_pnl": -30},
            ],
        },
    }
    manager = SimpleNamespace(repository=SimpleNamespace(get=lambda _: source))
    _, _, summary = review(manager, "batch-source")
    assert summary["closed_trades"] == 2
    assert summary["win_rate"] == 50
    assert summary["profit_factor"] == pytest.approx(100 / 30)
    assert not summary["shared_account_return_verified"]
    source["report"]["rows"].pop()
    with pytest.raises(ValueError, match="reconcile"):
        review(manager, "batch-source")


@pytest.mark.parametrize("period", [None, "5y"])
def test_comparison_requests_preserve_source_account_scope(period):
    calls = []

    def submit(kind, payload, *, matched_source_id):
        calls.append((kind, payload, matched_source_id))
        return {
            "batch_id": "new",
            "status": "queued",
            "request": {"partitions": [None] * 45},
        }

    source = {
        "batch_id": "batch-original",
        "strategy_id": core.PRIMARY,
        "stock_list": "NIFTY TOTAL MARKET",
        "request": {
            "symbols": ["A", "B"],
            "period": period,
            "settings": {"period": "5y"},
        },
    }
    result = submit_comparisons(
        SimpleNamespace(submit=submit),
        source,
        {"risk_fraction": 0.02, "initial_capital": 100000, "max_positions": 3},
    )
    assert [row[1]["strategy_id"] for row in calls] == [core.MEDIUM, core.PRIMARY]
    assert [row[1]["move_stop_after_partial"] for row in calls] == [False, True]
    assert all(
        row[2] == "batch-original" and row[1]["symbols"] == ["A", "B"] for row in calls
    )
    assert all(
        row["partition_count"] == 45 and row["orders_submitted"] == 0 for row in result
    )


def test_yearly_engine_executes_risk_sized_next_session_partial_and_lock():
    import pandas as pd

    days = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"])
    frame = pd.DataFrame(
        {
            "open": [108, 109, 112, 126],
            "high": [110, 114, 126, 141],
            "low": [105, 108, 111, 125],
            "close": [109, 112, 125, 140],
            "volume": 160,
        },
        index=days,
    )
    evidence = {
        k.replace("FIB_MONTH_", "FIB_YEAR_"): v
        for k, v in weekly_evidence()["row"].items()
    }
    frame.loc[days[1], "prior_signal_close"] = 107
    frame.loc[days[1], "prior_signal_rsi"] = 58
    for key, value in evidence.items():
        frame.loc[days[1], "signal_" + key] = value
    result = NetVolumePivotBacktestEngine(core_profile=True).run(
        {"TEST": frame},
        strategy_id=core.NETVOL,
        mode="positional",
        interval="1wk",
        cost_bps=12,
        slippage_bps=5,
    )
    trade = result["trades"][0]
    assert trade["entry_at"].startswith("2026-12-07")
    assert trade["planned_initial_risk"] <= 500
    assert trade["entry_price"] * trade["quantity"] < 10000
    assert trade["transaction_costs"] > 0
    assert len(trade["exit_legs"]) == 2


@pytest.mark.parametrize("period", [None, "5y"])
def test_matched_accounts_preserve_partition_membership(tmp_path, monkeypatch, period):
    from core.database import initialize_database
    from database.repositories.backtest_results import BacktestResultsRepository
    from services.research_batches import ResearchBatchManager

    monkeypatch.setattr(
        "services.research_batches.horizon_strategy",
        lambda *args: {
            "short_borrow_available": False,
            "interval": "1d",
            "mode": "positional",
            "period": "5y",
        },
    )
    monkeypatch.setattr("scanner.approved_strategies.active", lambda _: True)
    monkeypatch.setattr(
        "services.research_batches.validate_backtest_capacity", lambda *args: None
    )
    path = str(tmp_path / "research.db")
    initialize_database(path)
    technical = SimpleNamespace(
        repository=BacktestResultsRepository(db_path=path),
        _symbols=lambda symbols: symbols,
    )
    manager = ResearchBatchManager(technical, import_history=False, isolated=False)
    # Capture admission without starting provider work.
    manager._pool.shutdown(wait=True)
    manager._pool = SimpleNamespace(
        submit=lambda *args: SimpleNamespace(
            add_done_callback=lambda _: None, done=lambda: True
        ),
        shutdown=lambda **_: None,
    )
    parts = [{"symbols": [f"STOCK{index}"], "settings": {}} for index in range(45)]
    symbols = [part["symbols"][0] for part in parts]
    source = {
        "kind": "backtest",
        "status": "completed",
        "stock_list": "NIFTY TOTAL MARKET",
        "request": {
            "period": period,
            "settings": {"period": "5y"},
            "partitions": parts,
        },
    }
    original_get = manager.repository.get
    monkeypatch.setattr(
        manager.repository,
        "get",
        lambda key: source if key == "source" else original_get(key),
    )
    payload = {
        "symbols": symbols,
        "horizon": "long_term",
        "strategy_id": core.MEDIUM,
        "stock_list": "NIFTY TOTAL MARKET",
        "period": "5y",
        "risk_fraction": 0.02,
    }
    try:
        batch = manager.submit("backtest", payload, matched_source_id="source")
        assert [p["symbols"] for p in batch["request"]["partitions"]] == [
            p["symbols"] for p in parts
        ]
        with pytest.raises(ValueError, match="stock order"):
            manager.submit(
                "backtest",
                {**payload, "symbols": symbols[::-1]},
                matched_source_id="source",
            )
    finally:
        manager.close(wait=False)
        technical.repository.close()


def test_core_service_records_actual_research_risk_and_yearly_pivots(
    tmp_path, monkeypatch
):
    import pandas as pd

    from core.database import initialize_database
    from database.repositories.backtest_results import BacktestResultsRepository
    from services.portfolio_backtest_service import PortfolioBacktestService
    from services.technical_trading_service import TechnicalTradingService

    enable(monkeypatch)
    monkeypatch.setenv("TRENDFORGE_RESEARCH_SCRATCH_DIR", str(tmp_path))
    frame = pd.DataFrame(
        {"open": 100, "high": 103, "low": 99, "close": 102, "volume": 100},
        index=pd.bdate_range("2024-01-01", "2026-12-09", tz="Asia/Kolkata"),
    )

    class Market:
        def batch_candles_with_errors(self, symbols, **kwargs):
            return {symbol: frame for symbol in symbols}, {}

    path = str(tmp_path / "netvol.sqlite")
    initialize_database(path)
    repository = BacktestResultsRepository(db_path=path)
    try:
        service = TechnicalTradingService(market_data=Market(), repository=repository)
        result = PortfolioBacktestService(service).run(
            symbols=["RELIANCE"],
            mode="positional",
            strategy_id=core.NETVOL,
            report_horizon="long_term",
            risk_fraction=0.02,
            max_positions=3,
            now=pd.Timestamp("2026-12-09 17:00", tz="Asia/Kolkata"),
        )
        assert result["parameters"]["pivot_period"] == "YEAR"
        assert result["parameters"]["risk_fraction"] == 0.02
        assert result["parameters"]["allocation_per_trade"] is None
        assert result["parameters"]["max_positions"] == 3
        assert result["parameters"]["max_position_fraction"] == 0.333
        assert result["report"]["parameters"]["pivot_period"] == "YEAR"
    finally:
        repository.close()


def test_private_research_campaign_is_consumed_once_without_order_execution(
    tmp_path, monkeypatch
):
    import asyncio
    import json
    from datetime import UTC, datetime, timedelta

    from core.database import initialize_database
    from database.database import Database
    from services import positional_core_campaign as campaign

    enable(monkeypatch)
    monkeypatch.setattr(campaign, "host_role", lambda: "research")
    path = str(tmp_path / "campaign.db")
    initialize_database(path)
    db = Database(path)
    manager = SimpleNamespace(repository=SimpleNamespace(db=db))
    app = SimpleNamespace(
        state=SimpleNamespace(research_manager_getter=lambda: manager)
    )
    monkeypatch.setenv(
        campaign.ENV,
        json.dumps(
            {
                "request_id": "a" * 32,
                "long_batch": "batch-" + "b" * 32,
                "netvol_batch": "batch-" + "c" * 32,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            }
        ),
    )
    monkeypatch.setattr(campaign, "review", lambda *args: ({}, {}, {"verified": True}))
    calls = []
    monkeypatch.setattr(
        campaign,
        "submit_comparisons",
        lambda *args: calls.append(args) or [{"batch_id": "new"}],
    )

    async def run():
        for _ in range(2):
            await campaign.start(
                app,
                kite_getter=lambda: SimpleNamespace(
                    profile=lambda: {"user_id": "user"}
                ),
            )

    try:
        asyncio.run(run())
        assert len(calls) == 1
        record = db.fetchone(
            "SELECT value FROM settings WHERE key=?",
            ("positional.core.research:" + "a" * 32,),
        )
        assert json.loads(record["value"])["status"] == "submitted"
    finally:
        db.close()
