"""Display-only Fibonacci extensions; entry and exit targets remain separate."""

from math import isfinite

RATIOS = ((4, 1.272), (5, 1.618), (6, 2.0))


def extend_levels(levels):
    result = dict(levels)
    try:
        pivot = float(levels["P"])
        span = float(levels["R3"]) - pivot
    except (KeyError, TypeError, ValueError):
        return result
    if not isfinite(pivot) or not isfinite(span) or pivot <= 0 or span <= 0:
        return result
    for index, ratio in RATIOS:
        for side, sign in (("R", 1), ("S", -1)):
            value = pivot + sign * ratio * span
            if isfinite(value) and value > 0:
                result[f"{side}{index}"] = value
    return result
