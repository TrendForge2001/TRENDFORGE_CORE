"""Gemini five-strategy revision, shared by research and paper execution."""

import math

import pandas as pd

VERSION = "approved-horizon-strategies-v3-gemini-loss-controls"
POSITIONAL = frozenset({"tf_medium_ema50_100", "tf_long_ema100_200"})
SWING = frozenset({"tf_swing_ema20_50_rsi_volume", "tf_swing_vwma9_26_rsi_volume"})
PIVOT = "tf_ema20_50_bullish_pivot"
TARGETED = POSITIONAL | SWING | {PIVOT}
REGIME_COLUMNS = ("NIFTY50_CLOSE", "NIFTY50_EMA50")


def revised(plan):
    return (
        isinstance(plan, dict)
        and plan.get("policy_version") == VERSION
        and plan.get("strategy_id") in TARGETED
    )


def regime_pass(row):
    values = [row.get(key) for key in REGIME_COLUMNS]
    try:
        close, ema = map(float, values)
        return math.isfinite(close) and math.isfinite(ema) and close > ema > 0
    except (TypeError, ValueError):
        return False


def attach_regime(frame, daily):
    """Match completed index closes by IST session; never forward-fill a gap."""
    result = frame.copy()
    for key in REGIME_COLUMNS:
        result[key] = float("nan")
    if daily is None or daily.empty:
        return result
    index = pd.DatetimeIndex(daily.index)
    index = (
        index.tz_localize("Asia/Kolkata")
        if index.tz is None
        else index.tz_convert("Asia/Kolkata")
    )
    series = pd.Series(
        pd.to_numeric(daily["close"], errors="coerce").to_numpy(),
        index=index.normalize(),
    ).sort_index()
    if (
        series.index.has_duplicates
        or not series.map(lambda x: math.isfinite(x) and x > 0).all()
    ):
        return result
    ema = series.ewm(span=50, adjust=False, min_periods=50).mean()
    dates = pd.DatetimeIndex(frame.index)
    dates = (
        dates.tz_localize("Asia/Kolkata")
        if dates.tz is None
        else dates.tz_convert("Asia/Kolkata")
    )
    result["NIFTY50_CLOSE"] = series.reindex(dates.normalize()).to_numpy()
    result["NIFTY50_EMA50"] = ema.reindex(dates.normalize()).to_numpy()
    return result


def protect(plan):
    """Keep structural references, but constrain size and protect swing exits."""
    key, entry, stop = plan["strategy_id"], plan["entry"], plan["stoploss"]
    if key not in TARGETED:
        return plan
    plan.update(
        capital_fraction_cap=0.33,
        strategy_risk_fraction=0.02 if key in POSITIONAL else 0.005,
    )
    if key in POSITIONAL:
        plan["bearish_exit_policy"] = "disabled"
        return plan
    distance = entry - stop
    if distance / entry < 0.02 - 1e-12:
        return {}
    effective = max(distance, entry * 0.035)
    plan.update(sizing_distance=effective, stop_is_resting_order=True)
    if key == PIVOT:
        target = plan.get("target2")
        if target is None or target - entry < max(1.5 * effective, entry * 0.04) - 1e-9:
            return {}
        plan["research_only"] = True
    else:
        plan.update(
            partial_target=entry + 1.5 * effective,
            move_stop_to_breakeven=True,
            partial_exits=True,
        )
    return plan
