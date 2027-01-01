"""Completed NSE opening-block volume breakout and next-candle entry rules."""

from datetime import time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from scanner.portfolio_policy import number

IST = ZoneInfo("Asia/Kolkata")
NEXT_CANDLE = time(13, 15)
SESSION_CLOSE = time(15, 30)
STRATEGY_ID = "tf_four_hour_volume_breakout"
VOLUME_STRATEGIES = {STRATEGY_ID: 2, "tf_four_hour_volume_breakout_3x": 3}
VOLUME_PERIOD = 20
MIN_VOLUME_MULTIPLE = 2.0


def opening_blocks(bars, now):
    """Aggregate the sixteen observed 15-minute candles in each full block."""
    if not isinstance(bars.index, pd.DatetimeIndex) or bars.index.has_duplicates:
        raise ValueError("Unique candle timestamps are required")
    local = bars.sort_index().copy()
    local.index = (
        local.index.tz_localize(IST)
        if local.index.tz is None
        else local.index.tz_convert(IST)
    )
    current = pd.Timestamp(now)
    current = (
        current.tz_localize(IST) if current.tzinfo is None else current.tz_convert(IST)
    )
    records = []
    for session, day in local.groupby(local.index.normalize()):
        start = session + pd.Timedelta(hours=9, minutes=15)
        if start + pd.Timedelta(hours=4) > current:
            continue
        expected = pd.date_range(start, periods=16, freq="15min")
        if not expected.isin(day.index).all():
            continue
        block = day.loc[expected, ["open", "high", "low", "close", "volume"]]
        if (
            not np.isfinite(block.to_numpy(dtype=float)).all()
            or (block["volume"] < 0).any()
            or (block[["open", "high", "low", "close"]] <= 0).any().any()
        ):
            continue
        records.append(
            {
                "start": start,
                "open": block.open.iloc[0],
                "high": block.high.max(),
                "low": block.low.min(),
                "close": block.close.iloc[-1],
                "volume": block.volume.sum(),
            }
        )
    return pd.DataFrame.from_records(
        records, columns=["start", "open", "high", "low", "close", "volume"]
    ).set_index("start")


def breakout(blocks, pivots):
    """Use comparable opening-block volumes and a bullish pivot cross or reversal."""
    if len(blocks) <= VOLUME_PERIOD:
        return None
    prior, current = blocks.iloc[-2], blocks.iloc[-1]
    average = blocks.volume.iloc[-VOLUME_PERIOD - 1 : -1].mean()
    if average <= 0 or current.close <= current.open:
        return None
    multiple = current.volume / average
    if multiple < MIN_VOLUME_MULTIPLE:
        return None
    levels = sorted(
        {value for raw in pivots.values() if (value := number(raw)) and value > 0}
    )
    body = current.close - current.open
    hammer = (
        min(current.open, current.close) - current.low >= 2 * body
        and current.high - current.close <= body
    )
    engulfing = (
        prior.close < prior.open
        and current.open <= prior.close
        and current.close >= prior.open
    )
    crossed = [level for level in levels if prior.close <= level < current.close]
    bounced = [
        level
        for level in levels
        if current.low <= level <= current.open and (hammer or engulfing)
    ]
    if not (crossed or bounced):
        return None
    return {
        "signal_at": blocks.index[-1].isoformat(),
        "entry_pivot": max(crossed + bounced),
        "volume_multiple": float(multiple),
        "pivots": levels,
    }


def next_candle_plan(signal, fill, now, *, tick=0.05):
    """Accept fills during the next session candle only and freeze the bracket."""
    from scanner.approved_strategies import tick_price

    stamp = pd.Timestamp(signal["signal_at"]).tz_convert(IST)
    current = pd.Timestamp(now)
    current = (
        current.tz_localize(IST) if current.tzinfo is None else current.tz_convert(IST)
    )
    if (
        current.date() != stamp.date()
        or not NEXT_CANDLE <= current.time() < SESSION_CLOSE
        or (fill := number(fill)) is None
        or fill <= signal["entry_pivot"]
    ):
        return {}
    stop = tick_price(signal["entry_pivot"] - tick, tick, False)
    targets = [
        tick_price(level, tick, True)
        for level in signal["pivots"]
        if level >= fill * 1.05 - 1e-8
    ]
    if stop is None or stop <= 0 or not targets or targets[0] > fill * 1.10 + 1e-8:
        return {}
    return {"entry": fill, "stoploss": stop, "target2": targets[0]}
