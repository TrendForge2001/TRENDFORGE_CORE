import pandas as pd
import pytest

from scanner import approved_strategies as rules
from services.approved_paper_plan import from_signal


@pytest.fixture
def swing():
    key = rules.IDS[2]
    context = rules.context_for(key, "swing")
    row = pd.Series(
        {
            "open": 99.8,
            "close": 100.2,
            "EMA_20": 100.0,
            "EMA_50": 99.8,
            "volume": 200,
            "VOL_SMA_60_PREV": 100,
            "RSI_WILDER_14": 65,
            "EMA_RESEARCH_BARS": 100,
            "NIFTY50_CLOSE": 201,
            "NIFTY50_EMA50": 200,
            "FIB_WEEK_S1": 95,
            "FIB_WEEK_P": 100,
            "FIB_WEEK_R1": 104,
            "FIB_WEEK_R2": 108,
        },
        name=pd.Timestamp("2026-12-07"),
    )
    previous = pd.Series({"EMA_20": 99, "EMA_50": 99.5, "RSI_WILDER_14": 61})
    return key, context, previous, row


def test_crossover_and_fill_bounds(swing):
    key, context, previous, row = swing
    signal = rules.evaluate(previous, row, context, key)
    assert signal["signal"] == "BUY"
    plan = from_signal(key, signal["entry_plan"], 100.5)
    assert (plan["stoploss"], plan["partial_target"], plan["target2"]) == (
        100,
        104,
        108,
    )
    assert plan["capital_fraction_cap"] == 0.33
    with pytest.raises(ValueError, match="Actual quote"):
        from_signal(key, signal["entry_plan"], 100.81)
    row["RSI_WILDER_14"] = 60
    assert rules.evaluate(previous, row, context, key)["signal"] != "BUY"


def test_volume_breakout_without_crossover(swing):
    key, context, previous, row = swing
    previous["EMA_20"] = 99.7
    row["volume"] = 300
    assert rules.evaluate(previous, row, context, key)["signal"] != "BUY"
    row["volume"] = 301
    assert rules.evaluate(previous, row, context, key)["signal"] == "BUY"
    previous["RSI_WILDER_14"] = 66
    assert rules.evaluate(previous, row, context, key)["signal"] != "BUY"


def test_breakdown_and_post_partial_trail(swing):
    key, context, previous, row = swing
    plan = rules.plan_for(key, row, context)
    row.update(pd.Series({"close": 99.5, "RSI_WILDER_14": 45, "volume": 101}))
    assert (
        rules.closed_exit(previous, row, plan, context)
        == "EMA20_RSI_VOLUME_BREAKDOWN_EXIT"
    )
    row.update(pd.Series({"close": 102, "EMA_20": 101, "volume": 90}))
    plan["partial_taken"] = True
    assert rules.closed_exit(previous, row, plan, context) is None
    assert plan["stoploss"] == 101
