"""Candle-signed volume shared by report displays."""

from math import isfinite


def signed_net_volume(candle):
    """Return +volume for up candles, -volume for down candles, zero for dojis."""
    try:
        opening, close, volume = (
            float(candle[key]) for key in ("open", "close", "volume")
        )
    except (KeyError, TypeError, ValueError):
        return None
    if not all(isfinite(value) for value in (opening, close, volume)) or volume < 0:
        return None
    return volume if close > opening else -volume if close < opening else 0.0
