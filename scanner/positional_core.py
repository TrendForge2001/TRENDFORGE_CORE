"""Owner-selected positional core; a research result is not live qualification."""

import os

VERSION = "positional-core-risk-v3"
PROFILE_VERSION = "selected-positional-core-v3"
PRIMARY = "tf_long_ema100_200"
MEDIUM = "tf_medium_ema50_100"
NETVOL = "tf_netvol_ema_rsi_pivot"


def enabled():
    return all(
        os.getenv(key, "").lower() == "true"
        for key in (
            "TRENDFORGE_POSITIONAL_PAPER_ENABLED",
            "TRENDFORGE_POSITIONAL_RISK_ENABLED",
            "TRENDFORGE_POSITIONAL_CORE_ENABLED",
        )
    )


def weekly_yearly(key):
    return enabled() and key == NETVOL


def priority(key):
    return 0 if enabled() and key == PRIMARY else 1


FINAL_VERSION = "positional-flagships-risk-v4"
FINAL_PROFILE = "selected-positional-flagships-v4"
VWMA = "tf_daily_vwma20_50_rsi_fibonacci_yearly"
FLAGSHIPS = frozenset({PRIMARY, MEDIUM})
RESEARCH_CORE = FLAGSHIPS | {VWMA}


def finalized():
    return (
        enabled()
        and os.getenv("TRENDFORGE_POSITIONAL_FINAL_ENABLED", "").lower() == "true"
    )


def risk_version():
    return FINAL_VERSION if finalized() else VERSION


def profile_version():
    return FINAL_PROFILE if finalized() else PROFILE_VERSION


def research_key(key):
    return finalized() and key in RESEARCH_CORE
