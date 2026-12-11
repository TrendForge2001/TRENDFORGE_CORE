"""Previous completed calendar-month Fibonacci levels, never current-month OHLC."""

import numpy as np

from indicators.yearly_fibonacci import LEVELS


def monthly_levels(daily):
    local = daily.index
    if local.tz is not None:
        local = local.tz_convert("Asia/Kolkata")
    months = local.tz_localize(None).to_period("M")
    result = {}
    for offset, (month, group) in enumerate(daily.groupby(months)):
        # Discard the first observed month, which may start in its interior.
        if (
            offset == 0
            or len(group) < 10
            or group.index[0].day > 7
            or group.index[-1].day < month.days_in_month - 7
        ):
            continue
        high, low, close = group.high.max(), group.low.min(), group.close.iloc[-1]
        pivot, span = (high + low + close) / 3, high - low
        result[str(month + 1)] = {
            "P": pivot,
            **{f"R{i}": pivot + r * span for i, r in enumerate((0.382, 0.618, 1.0), 1)},
            **{f"S{i}": pivot - r * span for i, r in enumerate((0.382, 0.618, 1.0), 1)},
        }
    return result


def attach_monthly_levels(frame, levels):
    out = frame.copy()
    local = out.index
    if local.tz is not None:
        local = local.tz_convert("Asia/Kolkata")
    months = local.tz_localize(None).to_period("M")
    for name in LEVELS:
        out["FIB_MONTH_" + name] = [
            levels.get(str(month), {}).get(name, np.nan) for month in months
        ]
    return out
