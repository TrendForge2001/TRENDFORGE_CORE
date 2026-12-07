import pytest

from backtest.swing_loss_controls import PROFILE, apply

# Freeze the original independent research profile; current shared controls have separate coverage.
pytestmark = pytest.mark.usefixtures("previous_horizon_scope")

EMA = "tf_swing_ema20_50_rsi_volume"
PIVOT = "tf_ema20_50_bullish_pivot"


def controlled(stop, *, key=EMA, target=None, costs=0.0012, slip=0.0005):
    return apply(
        {"stoploss": stop, "target2": target, "stop_is_resting_order": False},
        strategy_id=key,
        entry=100.0,
        fee_rate=costs,
        slippage_rate=slip,
    )


def test_micro_stops_rejected_and_two_percent_boundary_allowed():
    assert controlled(99.99)[1] == "structural_stop_below_2pct"
    assert controlled(98)[1] is None


def test_floor_reduces_size_without_widening_stop_or_mutating_source():
    source = {"stoploss": 98.0, "target2": None}
    plan, reason = apply(
        source, strategy_id=EMA, entry=100.0, fee_rate=0.0, slippage_rate=0.0
    )
    assert reason is None
    assert plan["sizing_risk_per_share"] == pytest.approx(3.5)
    assert plan["stoploss"] == source["stoploss"] == 98
    assert "stop_is_resting_order" not in source
    assert plan["stop_is_resting_order"] is True
    assert plan["loss_control_profile"] == PROFILE


def test_pivot_target_room_accounts_for_costs_and_effective_risk():
    assert controlled(98, key=PIVOT, target=103)[1] == "net_target_room_below_1_5r"
    assert controlled(98, key=PIVOT, target=105.25, costs=0, slip=0)[1] is None
    assert controlled(98, key=PIVOT, target=105.25)[1] == "net_target_room_below_1_5r"
    assert controlled(98, key=PIVOT, target=110)[1] is None


def test_wide_risk_and_slippage_are_not_hidden_by_floor():
    plan, _ = controlled(90)
    assert plan["sizing_risk_per_share"] > 10


@pytest.mark.parametrize("stop", [float("nan"), float("inf"), 0, 101])
def test_invalid_references_block(stop):
    assert controlled(stop)[1] == "invalid_loss_control_inputs"


def test_profile_cannot_raise_positional_risk():
    with pytest.raises(ValueError):
        controlled(90, key="tf_long_ema100_200")


@pytest.mark.parametrize("gap", [False, True])
def test_engine_executes_protected_intrabar_and_gap_stops(gap):
    import pandas as pd

    from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine
    from tests.test_approved_horizon_strategies import pair

    key, context, previous, signal = pair(3)
    entered = signal.copy()
    entered.name += pd.Timedelta(days=1)
    entered["open"], entered["high"] = 112.0, 113.0
    entered["low"] = 109.0 if gap else 90.0
    bars = [previous, signal, entered]
    if gap:
        following = entered.copy()
        following.name += pd.Timedelta(days=1)
        following["open"], following["close"] = 100.0, 100.0
        following["high"], following["low"] = 101.0, 99.0
        bars.append(following)
    result = ApprovedStrategyBacktestEngine().run(
        {"ABC": pd.DataFrame(bars)},
        strategy_id=key,
        mode=context.mode,
        interval=context.interval,
    )
    trade = result["trades"][0]
    assert trade["exit_reason"] == "STOPLOSS"
    assert trade["quantity"] * trade["sizing_risk_per_share"] <= 500
    assert trade["capital_committed"] <= 100000 / 3
    assert result["metrics"]["loss_control_profile"] == PROFILE
    if gap:
        assert trade["exit_price"] == pytest.approx(99.95)
    assert result["metrics"]["net_profit"] == pytest.approx(
        sum(t["net_pnl"] for t in result["trades"])
    )


def test_single_and_shared_adapters_enable_controls_by_default():
    import pandas as pd

    from backtest.multi_strategy_backtest_engine import MultiStrategyBacktestEngine
    from backtest.portfolio_engine import SharedPortfolioEngine
    from tests.test_approved_horizon_strategies import pair

    key, context, previous, signal = pair(3)
    entered = signal.copy()
    entered.name += pd.Timedelta(days=1)
    entered["open"], entered["high"], entered["low"] = 112.0, 113.0, 90.0
    frame = pd.DataFrame([previous, signal, entered])
    shared = SharedPortfolioEngine().run(
        {"ABC": frame},
        strategy_id=key,
        mode=context.mode,
        interval=context.interval,
    )
    single = MultiStrategyBacktestEngine().run(
        frame,
        strategy_id=key,
        mode=context.mode,
        interval=context.interval,
        cost_bps=12.0,
        slippage_bps=5.0,
    )
    assert shared["metrics"]["loss_control_profile"] == PROFILE
    assert single.metrics["loss_control_profile"] == PROFILE
    assert shared["metrics"]["net_profit"] == pytest.approx(
        single.metrics["net_profit"]
    )


def test_unsupported_explicit_profile_is_rejected():
    from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine

    with pytest.raises(ValueError, match="independent long swing research"):
        ApprovedStrategyBacktestEngine().run(
            {},
            strategy_id=EMA,
            mode="swing",
            interval="1d",
            loss_control_profile="unknown",
        )
