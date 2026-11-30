"""Evaluate the latest completed NSE candle against the Streak catalog."""

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from indicators.ema_pivot import wilder_rsi14
from indicators.trend import TrendIndicators

INTERVALS = {"Day": "1d", "5min": "5m", "15min": "15m", "Hour": "60m"}


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).resolve().parents[1] / "frontend/src/lib/streak-scanners.json"
    return {row["id"]: row for row in json.loads(path.read_text(encoding="utf-8"))}


def evaluate(number, bars, daily=None):
    """Return (matches, metric). A missing dependency raises ValueError."""
    opens, highs, lows, closes = (bars[key] for key in ("open", "high", "low", "close"))
    opening_price, closing_price, high, low = (
        opens.iat[-1],
        closes.iat[-1],
        highs.iat[-1],
        lows.iat[-1],
    )
    body, width = abs(closing_price - opening_price), high - low
    upper, lower = (
        high - max(opening_price, closing_price),
        min(opening_price, closing_price) - low,
    )

    if number in (1, 2):
        change = 100 * (closing_price / closes.iat[-2] - 1)
        return (
            closing_price >= closes.iat[-2] * 1.01
            if number == 1
            else closing_price <= closes.iat[-2] * 0.99
        ), change
    if number in (3, 4):
        opening = bars.loc[bars.index.normalize() == bars.index[-1].normalize()]
        expected = pd.date_range(
            bars.index[-1].normalize() + pd.Timedelta(hours=9, minutes=15),
            periods=7,
            freq="5min",
        )
        if bars.index[-1] < expected[-1]:
            return False, None
        if not expected[:6].isin(opening.index).all() or len(opening) < 7:
            raise ValueError("Opening range candles missing")
        if opening.index[-1] - opening.index[-2] != pd.Timedelta(minutes=5):
            raise ValueError("Previous five-minute candle missing")
        level = opening.loc[expected[:6], "high" if number == 3 else "low"]
        if number == 3:
            return closing_price > level.max() >= opening["close"].iat[-2], level.max()
        return closing_price < level.min() <= opening["close"].iat[-2], level.min()
    if number in (5, 6):
        sign = 1 if number == 5 else -1
        return all(
            (series.diff().iloc[-2:] * sign > 0).all() for series in (highs, lows)
        ), None
    if number in (7, 8, 16, 22, 31):
        if number in (22, 31):
            averages = closes.rolling(200).mean()
            current, prior = averages.iat[-1], averages.iat[-2]
            matched = (
                closing_price < current and closes.iat[-2] >= prior
                if number == 22
                else closing_price > current and closes.iat[-2] <= prior
            )
            return matched, current
        fast, slow = closes.iloc[-21:].mean(), closes.iloc[-50:].mean()
        if number == 7:
            return closing_price > fast > slow, fast
        if number == 8:
            return closing_price < fast < slow < closes.iloc[-200:].mean(), fast
        return closing_price < fast <= slow, fast
    if number in (9, 10):
        change = 100 * (closing_price / opening_price - 1)
        return (
            closing_price >= opening_price * 1.005
            if number == 9
            else closing_price <= opening_price * 0.995
        ), change
    if number in (11, 12, 18):
        previous_open, previous_close = opens.iat[-2], closes.iat[-2]
        if number == 11:
            return (
                previous_close < previous_open
                and closing_price > opening_price
                and opening_price <= previous_close
                and closing_price >= previous_open,
                None,
            )
        if number == 12:
            return (
                previous_close > previous_open
                and closing_price < opening_price
                and opening_price >= previous_close
                and closing_price <= previous_open,
                None,
            )
        return previous_close < opening_price < closing_price < previous_open, None
    if number in (13, 14, 30):
        volume = bars["volume"]
        average = volume.iloc[-21:-1].mean()
        if average <= 0:
            raise ValueError("Prior volume baseline unavailable")
        multiple = volume.iat[-1] / average
        if number == 13:
            return closing_price > highs.iat[-2] and multiple > 1, multiple
        if number == 14:
            return closing_price < lows.iat[-2] and multiple > 1, multiple
        return closing_price > highs.iloc[
            -11:-1
        ].max() and closing_price > opening_price and multiple >= 2, multiple
    if number in (15, 23, 24, 35):
        rsi = wilder_rsi14(closes)
        value = rsi.iat[-1]
        if number == 15:
            return value > 30 >= rsi.iat[-2], value
        if number == 23:
            return value > 70, value
        if number == 24:
            return value < 30, value
        return bool((rsi.diff().iloc[-4:] < 0).all()), value
    if number in (17, 32):
        if number == 17:
            level = highs.iloc[-253:-1].max()
            return closing_price > level and closes.iat[-2] <= highs.iloc[
                -254:-2
            ].max(), level
        level = lows.iloc[-253:-1].min()
        return closing_price < level and closes.iat[-2] >= lows.iloc[
            -254:-2
        ].min(), level
    if number in (19, 20):
        wick, other = (upper, lower) if number == 19 else (lower, upper)
        return body > 0 and wick >= 2 * body and other <= 0.3 * body, None
    if number == 21:
        return width > 0 and body <= 0.10 * width, None
    if number in (25, 26):
        distance = abs(opening_price - (high if number == 25 else low)) / opening_price
        return distance <= 0.0005, distance * 100
    if number in (27, 28):
        direction = (
            closing_price < opening_price
            if number == 27
            else closing_price > opening_price
        )
        return direction and body >= 0.85 * width and max(
            upper, lower
        ) <= 0.05 * width, None
    if number in (29, 36):
        ceiling = highs.iloc[-21:-1].max()
        tightness = (ceiling - lows.iloc[-21:-1].min()) / closes.iat[-2]
        return closing_price > ceiling and tightness <= (
            0.02 if number == 29 else 0.03
        ), ceiling
    if number in (33, 34):
        line = TrendIndicators.add_supertrend(bars.copy(), length=7, multiplier=3)[
            "SUPERTREND_7_3"
        ]
        current, prior = line.iat[-1], line.iat[-2]
        if number == 33:
            return closing_price < current and closes.iat[-2] >= prior, current
        return closing_price > current and closes.iat[-2] <= prior, current
    if number == 37:
        if daily is None or daily.empty:
            raise ValueError("Previous daily candle missing")
        prior = daily.iloc[-1]
        pivot = (prior["high"] + prior["low"] + prior["close"]) / 3
        base = (prior["high"] + prior["low"]) / 2
        percent = abs(2 * (pivot - base)) / pivot * 100
        return percent <= 0.50, percent
    raise ValueError("Unknown scanner")
