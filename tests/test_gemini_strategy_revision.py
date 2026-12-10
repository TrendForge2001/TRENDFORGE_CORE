from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine
from scanner import approved_strategies as rules
from scanner import gemini_policy as policy
from scanner.strategy_registry import get_strategy
from scanner.strategy_scope import require_entry_scope
from services.approved_paper_plan import from_signal
from tests.test_approved_horizon_strategies import pair


@pytest.fixture(autouse=True)
def frozen_gemini_revision(monkeypatch, previous_net_volume_catalog):
    monkeypatch.setattr(rules, "VERSION", policy.VERSION)


def setup(n=3):
    key, context, previous, row = pair(n)
    for item in (previous, row):
        item["NIFTY50_CLOSE"] = 200.0
        item["NIFTY50_EMA50"] = 190.0
    if n == 3:
        row["EMA_50"] = 106.0
    if n == 4:
        row["VWMA_26"] = 106.0
    return key, context, previous, row


@pytest.mark.parametrize("n", [3, 4])
def test_swing_regime_missing_bearish_or_equality_blocks(n):
    key, context, previous, row = setup(n)
    assert rules.plan_for(key, row, context)
    for close in (None, float("nan"), 189, 190):
        bad = row.copy()
        bad["NIFTY50_CLOSE"] = close
        result = rules.evaluate(previous, bad, context, key)
        assert result["entry_state"] != "ARMED"
        assert not result["checks"]["nifty50_close_above_daily_ema50"]
        assert not result["entry_plan"]


@pytest.mark.parametrize("n,field", [(3, "EMA_50"), (4, "VWMA_26")])
def test_swing_floor_actual_fill_and_half_target(n, field):
    key, context, _, row = setup(n)
    row[field] = 107.5
    plan = rules.plan_for(key, row, context)
    assert plan["sizing_distance"] == pytest.approx(110 * 0.035)
    assert plan["partial_target"] == pytest.approx(110 + 1.5 * 110 * 0.035)
    assert plan["move_stop_to_breakeven"] and plan["stop_is_resting_order"]
    assert from_signal(key, plan, 112)["entry"] == 112
    row[field] = 109
    assert not rules.plan_for(key, row, context)


@pytest.mark.parametrize("n", [5, 6])
def test_positional_bearish_exit_disabled_only_for_new_positions(n):
    key, context, previous, row = setup(n)
    plan = rules.plan_for(key, row, context)
    assert plan["strategy_risk_fraction"] == 0.02
    assert plan["capital_fraction_cap"] == 0.33
    fast, slow = (50, 100) if n == 5 else (100, 200)
    before, after = row.copy(), row.copy()
    before[f"EMA_{fast}"], before[f"EMA_{slow}"] = 120, 110
    after[f"EMA_{fast}"], after[f"EMA_{slow}"] = 105, 110
    after["close"], after["low"], after["RSI_WILDER_14"] = 100, 99, 60
    assert rules.bearish_setup(key, before, after, context)
    assert rules.closed_exit(before, after, deepcopy(plan), context) is None
    old = deepcopy(plan)
    old["policy_version"] = rules.EMA_VERSION
    old_context = rules.context_for(key, context.mode, policy_version=rules.EMA_VERSION)
    assert rules.closed_exit(before, after, old, old_context) == "BEARISH_SETUP_EXIT"


def test_pivot_remains_research_and_blocks_actual_paper_scope():
    assert get_strategy(policy.PIVOT)["paper_eligible"] is False
    with pytest.raises(ValueError, match="quarantined"):
        require_entry_scope(policy.PIVOT, mode="swing")
    require_entry_scope(policy.PIVOT, mode="swing", allow_research=True)
    source = dict(strategy_id=policy.PIVOT, entry=100.0, stoploss=97.0, target2=104.0)
    assert not policy.protect(deepcopy(source))
    source["target2"] = 106
    assert policy.protect(source)["stop_is_resting_order"]


def test_regime_join_does_not_fill_missing_or_future_sessions():
    dates = pd.date_range("2026-01-01", periods=65, freq="B", tz="Asia/Kolkata")
    daily = pd.DataFrame({"close": range(100, 165)}, index=dates)
    missing = dates[-2]
    daily = daily.drop(missing)
    result = policy.attach_regime(pd.DataFrame(index=dates), daily)
    assert pd.isna(result.loc[missing, "NIFTY50_CLOSE"])
    assert pd.isna(result.iloc[48].NIFTY50_EMA50)
    assert policy.regime_pass(result.iloc[-1])
    daily.loc[dates[-1], "close"] = 10000
    changed = policy.attach_regime(pd.DataFrame(index=dates), daily)
    pd.testing.assert_frame_equal(result.iloc[:-1], changed.iloc[:-1])


def test_swing_partial_then_break_even_and_gap_protection_in_replay():
    key, context, previous, signal = setup()
    entry = signal.copy()
    entry.name += pd.Timedelta(days=1)
    entry["open"], entry["high"], entry["low"], entry["close"] = 112, 124, 111, 122
    stop = entry.copy()
    stop.name += pd.Timedelta(days=1)
    stop["open"], stop["high"], stop["low"], stop["close"] = 110, 111, 108, 109
    result = ApprovedStrategyBacktestEngine().run(
        {"ABC": pd.DataFrame([previous, signal, entry, stop])},
        strategy_id=key,
        mode=context.mode,
        interval=context.interval,
        cost_bps=0,
        slippage_bps=0,
    )
    trade = result["trades"][0]
    assert len(trade["exit_legs"]) == 2
    assert trade["exit_legs"][0]["exit_reason"] == "SWING_1_5R_PARTIAL_PROFIT"
    assert (
        trade["exit_legs"][1]["exit_price"] == 110
    )  # a gap can exceed the BE reference
    assert trade["capital_committed"] <= 33000
    assert sum(leg["quantity"] for leg in trade["exit_legs"]) == trade["quantity"]


def test_paper_partial_stop_persists_and_restores(tmp_path, monkeypatch):
    from core.database import initialize_database
    from database.repositories.trade_repository import TradeRepository
    from services.paper_trading_runtime import PaperTradingRuntime

    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "paper.db"))
    initialize_database()
    key, context, _, row = setup()
    plan = rules.plan_for(key, row, context)
    runtime = PaperTradingRuntime(trades=TradeRepository())
    now = datetime(2026, 3, 4, 10, tzinfo=row.name.tzinfo)
    runtime.open(
        SimpleNamespace(
            symbol="ABC",
            side="BUY",
            quantity=20,
            price=110.0,
            stoploss=plan["stoploss"],
            target2=0.0,
            strategy_id=key,
            trade_mode="swing",
            paper_plan=plan,
        ),
        now=now,
    )
    exits = runtime.monitor({"ABC": plan["partial_target"] + 1}, now=now)
    assert exits[0]["quantity"] == 10
    assert runtime.portfolio.positions["ABC"].stoploss == 110
    restored = PaperTradingRuntime(trades=TradeRepository())
    assert restored.restore_open() == 1
    assert restored.portfolio.positions["ABC"].stoploss == 110
    exits = restored.monitor({"ABC": 109}, now=now)
    assert exits[0]["reason"] == "STOPLOSS"
    runtime.close()
    restored.close()


def test_positional_admission_uses_two_percent_but_respects_cash_caps():
    from services.execution_costs import MODES, model
    from services.paper_admission_policy import VERSION, admit, validate
    from services.trading_calendar import configured_calendar

    saved = dict(
        version=VERSION,
        capital=100000.0,
        cash_reserve=0.0,
        max_deployed_capital=100000.0,
        max_daily_entries=6,
        staged_risk_percent=0.5,
        daily_loss_basis="realized_plus_unrealized",
        risk_per_trade_percent=1.0,
        max_daily_loss_percent=3.0,
        max_open_positions=3,
        max_capital_per_trade_percent=100.0,
        minimum_rr=1.0,
        minimum_score=0.0,
        minimum_confidence=0.0,
        max_entries_per_scan=1,
        allowed_signals=["BUY"],
        costs={m: model(m) for m in MODES},
        calendar=configured_calendar(),
    )
    key, context, _, row = setup(5)
    plan = rules.plan_for(key, row, context)
    state = dict(
        open_positions=0,
        daily_entries=0,
        daily_realized_loss=0.0,
        daily_realized_pnl=0.0,
        unrealized_pnl=0.0,
        equity=100000.0,
        realized_pnl=0.0,
        committed=0.0,
    )
    result = admit(
        validate(saved),
        plan=plan,
        score=100,
        confidence=100,
        now=datetime(2026, 3, 4, 10, tzinfo=row.name.tzinfo),
        state=state,
    )
    assert result["risk_budget"] == 2000
    assert result["planned_initial_risk"] <= 2000
    assert result["quantity"] * plan["entry"] <= 33000
    state["committed"] = 99900
    blocked = admit(
        validate(saved),
        plan=plan,
        score=100,
        confidence=100,
        now=datetime(2026, 3, 4, 10, tzinfo=row.name.tzinfo),
        state=state,
    )
    assert not blocked["approved"]


def test_index_cache_fetches_real_index_once_and_refreshes_after_close():
    from services.yearly_reference import YearlyReferenceCache

    dates = pd.date_range("2026-01-01", periods=80, freq="B", tz="Asia/Kolkata")
    daily = pd.DataFrame(
        {
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": range(100, 180),
            "volume": 0.0,
        },
        index=dates,
    )
    daily["open"] = daily["close"]
    daily["high"] = daily["close"] + 2
    daily["low"] = daily["close"] - 1
    calls = []

    def batch(symbols, **kwargs):
        calls.append(symbols)
        return {"NIFTY 50": daily}, {}

    cache = YearlyReferenceCache()
    market = SimpleNamespace(batch_candles_with_errors=batch)
    morning = dates[-1] + pd.Timedelta(hours=10)
    closed = daily.iloc[:-1]
    first = cache.enrich_approved(
        closed, market_data=market, symbol="ABC", interval="1d", now=morning
    )
    assert policy.regime_pass(first.iloc[-1])
    cache.enrich_approved(
        closed, market_data=market, symbol="XYZ", interval="1d", now=morning
    )
    assert calls == [["NIFTY 50"]]
    evening = dates[-1] + pd.Timedelta(hours=16)
    late = cache.enrich_approved(
        daily, market_data=market, symbol="ABC", interval="1d", now=evening
    )
    assert policy.regime_pass(late.iloc[-1])
    assert calls == [["NIFTY 50"], ["NIFTY 50"]]


def test_quarantined_pivot_cannot_boost_other_strategies_consensus():
    from scanner.multi_strategy_engine import MultiStrategyEngine

    key, context, previous, row = setup(14)
    row["EMA_50"] = 104.0
    row["SWING_HIGHS_20"] = (130.0, 140.0)
    frame = pd.DataFrame([previous, row])
    result = MultiStrategyEngine().evaluate(
        frame,
        mode="swing",
        interval="1d",
        horizon="short_term",
        strategy_ids=[key, rules.IDS[2]],
    )
    by_key = {x["strategy_id"]: x for x in result["evaluations"]}
    assert by_key[key]["signal"] == "BUY"
    assert not by_key[key]["paper_eligible"]
    assert result["buy_strategy_ids"] == [rules.IDS[2]]
    assert result["buy_strategy_count"] == 1
