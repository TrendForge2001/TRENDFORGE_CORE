"""Two paper flagships, causal index gating and versioned VWMA re-tests."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
from scanner import positional_core as core
from scanner import positional_risk as risk
from scanner.vwma_yearly import add_indicators, prior_volume
from services.historical_positional_gate import HistoricalRegimeGate, load_gate
from services.paper_admission_policy import admit, capture
from services.positional_final_campaign import submit_one
from tests.test_pc_paper_account_policy import book as book
from tests.test_positional_risk_controls import NOW, state
from tests.test_selected_positional_paper import weekly_evidence
from tests.test_vwma_yearly_research import history, pivot_frame


def enabled(monkeypatch):
    for name in ("PAPER", "RISK", "CORE", "FINAL"):
        monkeypatch.setenv(f"TRENDFORGE_POSITIONAL_{name}_ENABLED", "true")


def test_v25_scope_and_legacy_monthly_and_yearly_positions_restore():
    env = {
        **os.environ,
        **{
            f"TRENDFORGE_POSITIONAL_{name}_ENABLED": "true"
            for name in ("PAPER", "RISK", "CORE", "FINAL")
        },
    }
    script = """
from scanner import positional_core as core, positional_paper as scope
from scanner.strategy_registry import REGISTRY_VERSION, get_strategy
from services.positional_paper_plan import at_fill
from services.approved_paper_plan import validate
from tests.test_selected_positional_paper import weekly_evidence

assert REGISTRY_VERSION == "strategy-v25-positional-flagships"
assert scope.IDS == core.FLAGSHIPS
assert scope.VERSION == core.FINAL_PROFILE
for key in core.FLAGSHIPS:
    assert get_strategy(key)["paper_eligible"]
    assert scope.PROFILES[key]["move_stop_after_partial"] is False
for key in (core.NETVOL, core.VWMA):
    assert not get_strategy(key)["paper_eligible"]
plan = at_fill(
    {**weekly_evidence(), "execution_profile": "selected-positional-paper-v2-risk"}, 112
)
assert (
    validate(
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
try:
    validate(
        core.NETVOL,
        plan,
        entry=112,
        stop=plan["stoploss"],
        target=140,
        mode="positional",
    )
except ValueError:
    pass
else:
    raise AssertionError("Quarantined research plan opened new paper position")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("key", list(core.FLAGSHIPS))
def test_both_flagships_have_two_percent_cost_aware_new_entry_risk(
    book, monkeypatch, key
):
    from services.positional_paper_plan import at_fill

    enabled(monkeypatch)
    old = at_fill(
        {**weekly_evidence(), "execution_profile": "selected-positional-paper-v2-risk"},
        112,
    )
    plan = risk.apply(
        {
            **old,
            "strategy_id": key,
            "entry": 100,
            "stoploss": 90,
            "partial_target": 125,
            "target2": 140,
        },
        version=core.FINAL_VERSION,
    )
    policy = {
        **capture(book.auto),
        "risk_per_trade_percent": 2,
        "staged_risk_percent": 0.5,
    }
    decision = admit(
        policy, plan=plan, score=100, confidence=100, now=NOW, state=state()
    )
    assert decision["approved"], decision["reasons"]
    assert 1500 < decision["planned_initial_risk"] <= 2000
    assert decision["allocation_budget"] <= 33300
    assert (
        risk.fraction({"strategy_id": core.MEDIUM, "risk_policy_version": core.VERSION})
        == 0.005
    )


def test_gate_cannot_use_entry_day_close_or_forward_fill_missing_session():
    rows = pd.DataFrame(
        {"close": [101, 99, 105], "EMA_50": 100, "RSI_WILDER_14": [60, 60, 47]},
        index=pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-22"]),
    )
    gate = HistoricalRegimeGate(rows)
    assert gate(pd.Timestamp("2026-12-21 09:15", tz="Asia/Kolkata")) is None
    assert (
        gate(pd.Timestamp("2026-12-22 09:15", tz="Asia/Kolkata"))
        == "regime_nifty50_below_ema50"
    )
    assert (
        gate(pd.Timestamp("2026-12-23 09:15", tz="Asia/Kolkata"))
        == "regime_nifty50_rsi_below_48"
    )
    assert (
        gate(pd.Timestamp("2026-12-24 09:15", tz="Asia/Kolkata"))
        == "regime_index_session_missing_or_unwarmed"
    )
    # A future index rally cannot unlock an earlier entry.
    future = rows.copy()
    future.loc[pd.Timestamp("2026-12-24")] = [10000, 100, 100]
    assert (
        HistoricalRegimeGate(future)(pd.Timestamp("2026-12-22"))
        == "regime_nifty50_below_ema50"
    )


def test_missing_index_provider_data_fails_backtest_closed():
    with pytest.raises(ValueError, match="regime history is unavailable"):
        load_gate(
            SimpleNamespace(candles=lambda *a, **k: pd.DataFrame()),
            first=pd.Timestamp("2022-01-01"),
            now=pd.Timestamp("2026-12-23"),
        )


def test_prior_volume_does_not_include_current_bar_and_preserves_old_lineage():
    frame = history().iloc[:100].copy()
    frame.iloc[-1, frame.columns.get_loc("volume")] = 1000000
    raw = add_indicators(frame)
    new = prior_volume(raw)
    assert pytest.approx(frame.volume.iloc[-21:-1].mean()) == new.iloc[-1].VOL_SMA_20
    assert raw.iloc[-1].VOL_SMA_20 > new.iloc[-1].VOL_SMA_20
    frame.iloc[-1, frame.columns.get_loc("volume")] *= 10
    assert (
        prior_volume(add_indicators(frame)).iloc[-1].VOL_SMA_20
        == new.iloc[-1].VOL_SMA_20
    )


def test_entry_gate_blocks_new_orders_but_never_suppresses_existing_exit():
    frame = pivot_frame()
    engine = VwmaYearlyBacktestEngine(finalized=True)
    args = dict(
        strategy_id=core.VWMA, mode="swing", interval="1d", slippage_bps=0, cost_bps=12
    )
    blocked = engine.run(
        {"EXAMPLE": frame}, entry_gate=lambda _: "regime_nifty50_below_ema50", **args
    )
    assert not blocked["trades"]
    assert blocked["rejection_counts"]["regime_nifty50_below_ema50"] > 0

    def gate(stamp):
        return (
            None
            if stamp.date() <= frame.index[2].date()
            else "regime_nifty50_below_ema50"
        )

    result = engine.run({"EXAMPLE": frame}, entry_gate=gate, **args)
    assert result["trades"]
    assert any(
        leg["exit_reason"] == "R1_PARTIAL_PROFIT"
        for leg in result["trades"][0]["exit_legs"]
    )


@pytest.mark.parametrize(
    "key,period", [(core.MEDIUM, "5y"), (core.PRIMARY, "5y"), (core.VWMA, "2y")]
)
def test_retests_match_each_saved_portfolio_and_disable_flagship_stop_lock(key, period):
    calls = []

    def submit(kind, payload, *, matched_source_id):
        calls.append((payload, matched_source_id))
        return {
            "batch_id": "new",
            "status": "queued",
            "request": {"partitions": [None] * 23},
        }

    source = {
        "batch_id": "source",
        "strategy_id": key,
        "stock_list": "NIFTY TOTAL MARKET",
        "request": {"symbols": ["A"], "settings": {"period": period}},
        "report": {},
    }
    result = submit_one(
        SimpleNamespace(submit=submit), source, {"max_positions": 3}, key, period
    )
    assert calls[0][0]["risk_fraction"] == 0.02
    assert calls[0][1] == "source"
    assert result["move_stop_after_partial"] is False
    assert result["orders_submitted"] == 0


def test_flagship_engine_gate_and_canonical_plan_round_trip():
    env = {
        **os.environ,
        **{
            f"TRENDFORGE_POSITIONAL_{name}_ENABLED": "true"
            for name in ("PAPER", "RISK", "CORE", "FINAL")
        },
    }
    script = """
import pandas as pd
from scanner import (
    positional_core as core,
    positional_risk as risk,
    approved_strategies as rules,
)
from services.approved_paper_plan import validate
from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine
from tests.test_approved_horizon_strategies import pair

for n in (5, 6):
    key, context, before, row = pair(n, mode="positional")
    plan = rules.plan_for(key, row, context)
    assert plan
    plan = risk.apply(plan, version=core.FINAL_VERSION)
    assert plan["strategy_risk_fraction"] == 0.02
    assert not plan.get("move_stop_to_breakeven", False)
    assert (
        validate(
            key,
            plan,
            entry=plan["entry"],
            stop=plan["stoploss"],
            target=plan["target2"],
            mode="positional",
        )
        == plan
    )
    frame = pd.DataFrame([before, row, row, row])
    frame.index = pd.date_range("2026-12-18", periods=4, freq="B", tz="Asia/Kolkata")
    result = ApprovedStrategyBacktestEngine().run(
        {"EXAMPLE": frame},
        strategy_id=key,
        mode="positional",
        interval="1d",
        horizon="long_term",
        entry_gate=lambda _: "regime_nifty50_below_ema50",
    )
    assert not result["trades"]
    assert result["rejection_counts"]["regime_nifty50_below_ema50"] > 0
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_v25_vwma_service_records_actual_risk_shifted_volume_and_index_replay(tmp_path):
    env = {
        **os.environ,
        **{
            f"TRENDFORGE_POSITIONAL_{name}_ENABLED": "true"
            for name in ("PAPER", "RISK", "CORE", "FINAL")
        },
        "FINAL_TEST_DB": str(tmp_path / "test.db"),
    }
    script = """
import os
from core.database import initialize_database
from database.repositories.backtest_results import BacktestResultsRepository
from scanner import positional_core as core
from scanner.vwma_yearly import FINAL_VERSION
from services.technical_trading_service import TechnicalTradingService
from services.portfolio_backtest_service import PortfolioBacktestService
from tests.test_vwma_yearly_research import history, NOW

frame = history()


class Market:
    def batch_candles_with_errors(self, symbols, **kwargs):
        return {symbol: frame for symbol in symbols}, {}

    def candles(self, symbol, **kwargs):
        assert symbol == "NIFTY 50"
        return frame


path = os.environ["FINAL_TEST_DB"]
initialize_database(path)
repo = BacktestResultsRepository(db_path=path)
try:
    tech = TechnicalTradingService(market_data=Market(), repository=repo)
    result = PortfolioBacktestService(tech).run(
        symbols=["EXAMPLE"],
        mode="swing",
        strategy_id=core.VWMA,
        period="2y",
        report_horizon="short_term",
        now=NOW,
    )
    params = result["parameters"]
    assert params["risk_fraction"] == 0.02
    assert params["volume_average"] == "SMA20_prev"
    assert params["exit_policy_version"] == FINAL_VERSION
    assert params["regime_gate_replayed"] is True
    assert params["global_regime_gate"]["same_day_index_close_used"] is False
    assert params["move_stop_after_partial"] is False
    assert params["bearish_setup_exit_enabled"] is False
    assert result["report"]["exit_policy_version"] == FINAL_VERSION
    assert all(
        "BEARISH_SETUP_EXIT" not in leg["exit_reason"]
        for trade in result["trades"]
        for leg in trade["exit_legs"]
    )
finally:
    repo.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_vwma_bearish_setup_exit_removed_only_for_new_research_lineage():
    frame = pivot_frame()

    class Engine(VwmaYearlyBacktestEngine):
        def evaluate_pair(self, previous, row, context, strategy_id):
            result = super().evaluate_pair(previous, row, context, strategy_id)
            if row.name == frame.index[3]:
                result = {**result, "exit_triggered": True}
            return result

    args = dict(
        strategy_id=core.VWMA,
        mode="swing",
        interval="1d",
        risk_fraction=0.02,
        slippage_bps=0,
        cost_bps=0,
    )
    old = Engine().run({"EXAMPLE": frame}, **args)
    new = Engine(finalized=True).run({"EXAMPLE": frame}, **args)
    assert any("BEARISH_SETUP_EXIT" in trade["exit_reason"] for trade in old["trades"])
    assert new["trades"]
    assert all(
        "BEARISH_SETUP_EXIT" not in trade["exit_reason"] for trade in new["trades"]
    )


def test_final_campaign_submits_three_matched_retests_only_once(tmp_path, monkeypatch):
    import asyncio
    import json
    from datetime import UTC, datetime, timedelta

    from core.database import initialize_database
    from database.database import Database
    from services import positional_final_campaign as campaign

    enabled(monkeypatch)
    monkeypatch.setattr(campaign, "host_role", lambda: "research")
    path = str(tmp_path / "campaign.db")
    initialize_database(path)
    db = Database(path)
    sources = {
        name: "batch-" + char * 32
        for name, char in zip(campaign.SOURCES, "abc", strict=True)
    }
    monkeypatch.setenv(
        campaign.ENV,
        json.dumps(
            {
                "request_id": "d" * 32,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                "source_batches": sources,
            }
        ),
    )
    calls = []

    def submit(kind, payload, *, matched_source_id):
        calls.append((payload, matched_source_id))
        return {
            "batch_id": "new" + str(len(calls)),
            "status": "queued",
            "request": {"partitions": [None] * 45},
        }

    manager = SimpleNamespace(repository=SimpleNamespace(db=db), submit=submit)
    app = SimpleNamespace(
        state=SimpleNamespace(research_manager_getter=lambda: manager)
    )

    def review(_, batch):
        name = next(name for name, value in sources.items() if value == batch)
        strategy, period = campaign.SOURCES[name]
        return (
            {
                "batch_id": batch,
                "strategy_id": strategy,
                "stock_list": "NIFTY TOTAL MARKET",
                "request": {"symbols": ["A"], "settings": {"period": period}},
                "report": {},
            },
            {"risk_fraction": 0.005},
            {"source_batch": batch},
        )

    monkeypatch.setattr(campaign, "review", review)

    async def run():
        for _ in range(2):
            await campaign.start(
                app,
                kite_getter=lambda: SimpleNamespace(
                    profile=lambda: {"user_id": "synthetic"}
                ),
            )

    try:
        asyncio.run(run())
        assert len(calls) == 3
        assert all(payload["risk_fraction"] == 0.02 for payload, _ in calls)
        assert {source for _, source in calls} == set(sources.values())
        record = db.fetchone(
            "SELECT value FROM settings WHERE key=?",
            ("positional.final.research:" + "d" * 32,),
        )
        assert json.loads(record["value"])["status"] == "submitted"
        monkeypatch.setattr(campaign, "host_role", lambda: "paper")
        assert campaign.start(app, kite_getter=lambda: None) is None
    finally:
        db.close()
