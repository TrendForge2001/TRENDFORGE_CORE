import pandas as pd
import pytest

from scanner import netvol_ema_rsi_pivot as strategy
from scanner.strategy_horizons import horizon_strategies


def test_scanner_routes_and_yearly_targets():
    for horizon, interval in (("short_term", "1d"), ("long_term", "1wk")):
        assert any(
            choice["strategy_id"] == strategy.STRATEGY_ID
            and choice["interval"] == interval
            for choice in horizon_strategies(horizon).values()
        )

    row = {
        "close": 112,
        "open": 109,
        "low": 108,
        "volume": 160,
        "EMA_20": 108,
        "EMA_50": 105,
        "RSI_WILDER_14": 60,
        "RSI_SMA_5": 57,
        "VOL_SMA_20_PREV": 100,
        "NET_VOLUME": 160,
        "NET_VOLUME_SUM_5": 210,
        "FIB_YEAR_S1": 90,
        "FIB_YEAR_P": 100,
        "FIB_YEAR_R1": 110,
        "FIB_YEAR_R2": 125,
        "FIB_YEAR_R3": 140,
    }
    frame = pd.DataFrame([{**row, "close": 107, "RSI_WILDER_14": 58}, row])
    plan = strategy.signal(frame, weekly=False, tick=0.05)["entry_plan"]
    assert plan["partial_target"] == 125
    assert plan["target2"] == 140
    assert plan["stoploss"] == pytest.approx(109.95)
    assert plan["sizing_distance"] == pytest.approx(112 * 0.035)
    frame.loc[1, "FIB_YEAR_R2"] = 111
    plan = strategy.signal(frame, weekly=True, tick=0.05)["entry_plan"]
    assert plan["target2"] == 140
    assert plan["partial_target"] is None
    frame.loc[1, ["close", "low", "NET_VOLUME"]] = [105, 104, -160]
    assert strategy.signal(frame, weekly=True, tick=0.05)["signal"] == "EXIT"
    frame.loc[1, "NET_VOLUME"] = -120
    assert strategy.signal(frame, weekly=True, tick=0.05)["signal"] == "WAIT"
