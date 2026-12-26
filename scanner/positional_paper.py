"""Explicit owner-selected forward-paper profiles; never a profitability claim."""

import os

from scanner import positional_core

LEGACY_VERSION = "selected-positional-paper-v1"
VERSION = (
    positional_core.profile_version()
    if positional_core.enabled()
    else "selected-positional-paper-v2-risk"
    if (
        os.getenv("TRENDFORGE_POSITIONAL_RISK_ENABLED", "").lower() == "true"
        and os.getenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "").lower() == "true"
    )
    else LEGACY_VERSION
)
NETVOL = "tf_netvol_ema_rsi_pivot"
VWMA = "tf_daily_vwma20_50_rsi_fibonacci_yearly"
EMA_IDS = frozenset({"tf_medium_ema50_100", "tf_long_ema100_200"})
PROFILES = {
    "tf_medium_ema50_100": {
        "universe": "NIFTY 50",
        "mode": "positional",
        "horizon": "long_term",
        "interval": "1d",
    },
    "tf_long_ema100_200": {
        "universe": "NIFTY 50",
        "mode": "positional",
        "horizon": "long_term",
        "interval": "1d",
    },
    VWMA: {
        "universe": "NIFTY 500",
        "mode": "swing",
        "horizon": "short_term",
        "interval": "1d",
    },
    NETVOL: {
        "universe": "NIFTY 500",
        "mode": "positional",
        "horizon": "weekly_positional",
        "pivot_period": "YEAR" if positional_core.enabled() else "MONTH",
        "interval": "1wk",
    },
}
if positional_core.finalized():
    for key in EMA_IDS:
        PROFILES[key]["move_stop_after_partial"] = False
    PROFILES[VWMA]["research_risk_percent"] = 2.0

IDS = EMA_IDS if positional_core.finalized() else frozenset(PROFILES)
FROZEN = frozenset(
    {
        "tf_pivot_reversal",
        "tf_macd_momentum_turn",
        "tf_donchian_breakout",
        "tf_adx_trend_pullback",
    }
)


def enabled():
    return os.getenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "").lower() == "true"


def risk_enabled():
    return (
        enabled()
        and os.getenv("TRENDFORGE_POSITIONAL_RISK_ENABLED", "").lower() == "true"
    )
