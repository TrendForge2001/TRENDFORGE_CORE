import pandas as pd

from scanner.four_hour_volume import breakout, next_candle_plan, opening_blocks


def test_only_complete_opening_blocks_can_signal_next_candle():
    sessions = pd.bdate_range("2026-11-30", periods=21, tz="Asia/Kolkata")
    dates = [
        stamp + pd.Timedelta(hours=9, minutes=15 + 15 * slot)
        for stamp in sessions
        for slot in range(25)
    ]
    bars = pd.DataFrame(
        {"open": 99, "high": 100, "low": 98, "close": 99, "volume": 100},
        index=dates,
    )
    last = sessions[-1]
    start = last + pd.Timedelta(hours=9, minutes=15)
    next_bar = last + pd.Timedelta(hours=13, minutes=15)
    bars.loc[start:next_bar, "volume"] = 200
    bars.loc[next_bar - pd.Timedelta(minutes=15), ["close", "high"]] = [101, 102]
    pivots = {"P": 100, "R1": 107}

    assert breakout(opening_blocks(bars, next_bar - pd.Timedelta(seconds=1)), pivots) is None
    assert breakout(opening_blocks(bars.drop(start), next_bar), pivots) is None
    signal = breakout(opening_blocks(bars, next_bar), pivots)
    assert signal["volume_multiple"] == 2
    assert next_candle_plan(signal, 101, next_bar) == {
        "entry": 101, "stoploss": 99.95, "target2": 107,
    }
    assert not next_candle_plan(signal, 104, next_bar)
    assert not next_candle_plan(signal, 101, next_bar + pd.Timedelta(days=1))
