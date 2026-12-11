"""Monthly/annual references and EMA identity must remain separate."""

import pandas as pd
import pytest

from indicators.monthly_fibonacci import attach_monthly_levels, monthly_levels
from scanner import netvol_ema_rsi_pivot as rules
from services import basket_paper_plan as plans


def evidence(strategy_id):
    fast, slow, period = rules.parameters(strategy_id)
    row = {
        "close": 112,
        "open": 109,
        "low": 108,
        "volume": 160,
        f"EMA_{fast}": 108,
        f"EMA_{slow}": 105,
        "RSI_WILDER_14": 60,
        "RSI_SMA_5": 57,
        "VOL_SMA_20_PREV": 100,
        "NET_VOLUME": 160,
        "NET_VOLUME_SUM_5": 210,
        **{
            f"FIB_{period}_{k}": v
            for k, v in {
                "S1": 110,
                "S2": 105,
                "S3": 100,
                "P": 115,
                "R1": 125,
                "R2": 140,
                "R3": 155,
            }.items()
        },
    }
    return {
        "strategy_id": strategy_id,
        "row": row,
        "previous": {"close": 107, "RSI_WILDER_14": 58},
    }


@pytest.mark.parametrize("strategy_id", sorted(rules.STRATEGY_IDS))
def test_same_momentum_and_risk_rules_with_variant_specific_emas_and_pivots(
    strategy_id,
):
    data = evidence(strategy_id)
    result = rules.signal_rows(
        data["previous"], data["row"], weekly=False, tick=0.05, strategy_id=strategy_id
    )
    assert result["signal"] == "BUY"
    plan = plans.plan_at_fill(
        {"policy_version": plans.VERSION, "signal_evidence": data}, 112
    )
    assert plan["strategy_id"] == strategy_id
    assert plan["fixed_allocation"] == 50000
    assert plan["stoploss"] == pytest.approx(104.95)
    assert plan["partial_target"] == 125 and plan["target2"] == 140
    data["row"]["RSI_WILDER_14"] = 75
    assert (
        rules.signal_rows(
            data["previous"],
            data["row"],
            weekly=False,
            tick=0.05,
            strategy_id=strategy_id,
        )["signal"]
        != "BUY"
    )


def test_long_exit_uses_ema50_and_not_ema20():
    row = evidence(rules.LONG_STRATEGY_ID)["row"]
    row.update(close=107, NET_VOLUME=-160, EMA_20=100)
    assert rules.distribution_exit(row, strategy_id=rules.LONG_STRATEGY_ID)
    assert not rules.distribution_exit(row)


def test_monthly_fibonacci_uses_only_prior_month_and_rolls_at_year_boundary():
    index = pd.bdate_range("2025-11-01", "2026-02-10", tz="Asia/Kolkata")
    daily = pd.DataFrame(
        {"open": 100, "high": 120, "low": 90, "close": 108, "volume": 100}, index=index
    )
    levels = monthly_levels(daily)
    assert levels["2026-01"]["P"] == 106
    assert levels["2026-01"]["R1"] == pytest.approx(106 + 0.382 * 30)
    original = attach_monthly_levels(daily, levels)
    changed = daily.copy()
    changed.loc[changed.index.month == 1, "high"] = 999
    amended = attach_monthly_levels(changed, monthly_levels(changed))
    january = original.index.month == 1
    pd.testing.assert_series_equal(
        original.loc[january, "FIB_MONTH_R1"], amended.loc[january, "FIB_MONTH_R1"]
    )
    assert (
        amended.loc[amended.index.month == 2, "FIB_MONTH_R1"].iloc[0]
        > original.loc[original.index.month == 2, "FIB_MONTH_R1"].iloc[0]
    )


def test_new_short_strategy_rejects_annual_only_evidence():
    data = evidence(rules.LONG_STRATEGY_ID)
    data["row"]["EMA_20"] = 108
    data["row"]["EMA_50"] = 105
    assert (
        rules.signal_rows(data["previous"], data["row"], weekly=False, tick=0.05)[
            "signal"
        ]
        != "BUY"
    )


def test_v7_positions_keep_annual_plan_and_fixed_allocation():
    data = evidence(rules.LONG_STRATEGY_ID)
    data["row"].update(EMA_20=108, EMA_50=105)
    result = plans.plan_at_fill(
        {"policy_version": plans.NET_VOLUME_V7, "signal_evidence": data}, 112
    )
    assert result["strategy_id"] == rules.STRATEGY_ID
    assert result["target2"] == 140
    assert result["fixed_allocation"] == 50000


@pytest.mark.parametrize(("mode", "interval"), [("swing", "1d"), ("positional", "1wk")])
def test_long_backtest_uses_ema50_100_and_annual_references(mode, interval):
    from backtest.netvol_pivot_engine import NetVolumePivotBacktestEngine

    dates = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"])
    frame = pd.DataFrame(
        {
            "open": [108, 109, 112, 126],
            "high": [110, 114, 126, 141],
            "low": [105, 108, 111, 125],
            "close": [109, 112, 125, 140],
            "volume": 160,
        },
        index=dates,
    )
    data = evidence(rules.LONG_STRATEGY_ID)
    frame.loc[dates[1], "prior_signal_close"] = 107
    frame.loc[dates[1], "prior_signal_rsi"] = 58
    for key, value in data["row"].items():
        frame.loc[dates[1], "signal_" + key] = value
    result = NetVolumePivotBacktestEngine().run(
        {"TEST": frame},
        strategy_id=rules.LONG_STRATEGY_ID,
        mode=mode,
        interval=interval,
        cost_bps=0,
        slippage_bps=0,
    )
    assert result["trades"][0]["entry_at"].startswith("2026-12-07")
    assert result["trades"][0]["entry_price"] == 112
