"""Explicit owner opt-in for the six current long-only paper strategies."""

import os

NET_VOLUME_IDS = frozenset({"tf_netvol_ema_rsi_pivot", "tf_netvol_long_term"})
EXPANSION_IDS = frozenset(
    {
        "tf_adx_trend_pullback",
        "tf_macd_momentum_turn",
        "tf_donchian_breakout",
        "tf_pivot_reversal",
    }
)
ALL_IDS = NET_VOLUME_IDS | EXPANSION_IDS


def all_enabled():
    return os.getenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "").lower() == "true"


def eligible_ids():
    from scanner import positional_paper

    if positional_paper.enabled():
        return positional_paper.IDS
    return ALL_IDS if all_enabled() else NET_VOLUME_IDS


def definition(row):
    from scanner import positional_paper

    if positional_paper.enabled():
        if row["strategy_id"] in positional_paper.FROZEN:
            return {
                **row,
                "paper_eligible": False,
                "implementation_status": "frozen_research",
            }
        return {**row, "paper_eligible": row["strategy_id"] in positional_paper.IDS}
    if all_enabled() and row["strategy_id"] in EXPANSION_IDS:
        return {
            **row,
            "paper_eligible": True,
            "implementation_status": "owner_enabled_paper",
            "risk_rules": [
                "Shared two-position account; ₹50,000 per trade including entry fees "
                "and whole-share rounding."
            ],
            "notes": [
                *row.get("notes", []),
                "Owner enabled long-only paper execution; shared two-position account.",
            ],
        }
    return row
