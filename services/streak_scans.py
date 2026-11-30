"""Market-data boundary for on-demand Streak scans."""

from datetime import datetime, time, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from scanner.streak_rules import INTERVALS, evaluate
from services.trading_calendar import is_market_day, latest_completed_session

SCAN_LOCK = Lock()
IST = ZoneInfo("Asia/Kolkata")
FIELDS = ["open", "high", "low", "close"]
MINIMUM = {17: 254, 32: 254}


def _expected_bar(now, interval):
    if interval == "1d":
        return pd.Timestamp(latest_completed_session(now), tz=IST)
    duration = timedelta(minutes=int(interval[:-1]))
    start = datetime.combine(now.date(), time(9, 15), IST)
    end = datetime.combine(now.date(), time(15, 30), IST)
    if not is_market_day(now) or now < start + duration:
        day = latest_completed_session(now)
        start = datetime.combine(day, time(9, 15), IST)
        end = datetime.combine(day, time(15, 30), IST)
    completed = (min(now, end) - start) // duration
    return pd.Timestamp(start + (completed - 1) * duration)


def _bars(technical, frame, interval, now):
    bars = technical._completed_bars(frame, interval=interval, now=now)
    bars.index = pd.DatetimeIndex([technical._as_ist(stamp) for stamp in bars.index])
    if interval == "1d":
        bars.index = bars.index.normalize()
    else:
        minutes = int(interval[:-1])
        offset = (bars.index.hour * 60 + bars.index.minute) - 555
        bars = bars[(offset >= 0) & (offset % minutes == 0) & (offset + minutes <= 375)]
    return bars


def run_scan(definition, symbols, technical, *, now=None):
    now = now.astimezone(IST) if now is not None else datetime.now(IST)
    number = definition["number"]
    interval = INTERVALS[definition["timeframe"]]
    expected = _expected_bar(now, interval)
    period = "420d" if interval == "1d" and definition["minBars"] >= 200 else "25d"
    frames, _ = technical.market_data.batch_candles_with_errors(
        symbols=symbols, period=period, interval=interval
    )
    daily = {}
    if number == 37 and frames:
        daily, _ = technical.market_data.batch_candles_with_errors(
            symbols=list(frames), period="12d", interval="1d"
        )
    minimum = MINIMUM.get(number, definition["minBars"])
    rows = []
    weights = {1, 2, 9, 10, 25, 26, 37}
    for symbol in symbols:
        record = {"symbol": symbol, "status": "unavailable"}
        rows.append(record)
        if symbol not in frames:
            record["reason"] = "Kite candle history unavailable"
            continue
        try:
            bars = _bars(technical, frames[symbol], interval, now)
            if bars.empty or bars.index[-1] != expected:
                raise ValueError("Latest completed candle unavailable")
            if len(bars) < minimum:
                raise ValueError(f"Requires {minimum} completed candles")
            fields = FIELDS + (["volume"] if number in (13, 14, 30) else [])
            window = bars[fields]
            if (
                not np.isfinite(window.to_numpy(dtype=float)).all()
                or (window[FIELDS] <= 0).any().any()
            ):
                raise ValueError("Invalid price or volume history")
            prior = None
            if symbol in daily:
                origin = expected.normalize()
                previous = latest_completed_session(origin.to_pydatetime())
                days = _bars(technical, daily[symbol], "1d", now)
                prior = days[days.index.date == previous]
            matches, metric = evaluate(number, bars, prior)
        except (ValueError, KeyError, TypeError) as exc:
            record["reason"] = (
                str(exc) if type(exc) is ValueError else "Invalid candle data"
            )
            continue
        record.update(
            status="match" if matches else "no_match",
            close=float(bars["close"].iat[-1]),
            metric=float(metric) if metric is not None else None,
            candle_at=expected.isoformat(),
        )
    if number in (1, 2):
        rows.sort(
            key=lambda row: (
                row["status"] != "match",
                (row.get("metric") or 0) * (-1 if number == 1 else 1),
            )
        )
    return {
        "scanner_id": definition["id"],
        "candle_at": expected.isoformat(),
        "rows": rows,
        "metric_unit": "%"
        if number in weights
        else "×"
        if number in (13, 14, 30)
        else "",
    }
