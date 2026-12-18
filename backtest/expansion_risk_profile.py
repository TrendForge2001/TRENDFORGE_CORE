"""Research-only structural-stop experiments; frozen paper plans are unchanged."""

from scanner import expansion_setups as native
from scanner.approved_strategies import tick_price

VERSION = "scanner-expansion-risk-research-v4-natural-stop-partials"
WIDE_STOP_IDS = frozenset({native.DONCHIAN, native.MACD})
RISK_SIZED = WIDE_STOP_IDS | {native.PIVOT}
TARGETED = RISK_SIZED


def settings(strategy_id):
    if strategy_id in TARGETED:
        return dict(
            max_positions=5 if strategy_id in WIDE_STOP_IDS else 2,
            risk_fraction=0.01,
            max_position_fraction=0.2 if strategy_id in WIDE_STOP_IDS else 0.5,
            allocation_per_trade=None,
            **(
                {"max_sl_dist_pct": 0.07, "wide_stop_policy": "reject_natural_stop"}
                if strategy_id in WIDE_STOP_IDS
                else {"min_sl_dist_pct": 0.02}
            ),
            stop_confirmation="intrabar_resting_stop",
            partial_exits=True,
            partial_profit_r=1.25,
            partial_fraction=0.5,
            move_stop_after_partial=True,
            post_partial_stop_entry_multiplier=1.003,
        )
    return dict(
        max_positions=2,
        allocation_per_trade=50000.0,
        stop_confirmation="intrabar_resting_stop",
    )


def plan(row, strategy_id, entry, tick, *, move_stop_after_partial=True):
    result = native.plan(row, strategy_id, entry, tick)
    if not result or strategy_id not in TARGETED:
        return result
    # Test the natural, tick-rounded structural reference at both signal and fill.
    # Never replace a wide structural reference with an artificial percentage/ATR stop.
    distance = (entry - result["stoploss"]) / entry
    if strategy_id in WIDE_STOP_IDS and distance > 0.07 + 1e-10:
        return {}
    if strategy_id == native.PIVOT and distance + 1e-10 < 0.02:
        return {}
    partial = tick_price(entry + 1.25 * result["risk_per_share"], tick, True)
    lock = tick_price(entry * 1.003, tick, True)
    if not entry < lock < partial < result["target2"]:
        return {}
    result.update(
        partial_target=partial,
        post_partial_stop=lock if move_stop_after_partial else None,
    )
    return result


def rejection_reason(row, strategy_id, entry, tick):
    natural = native.plan(row, strategy_id, entry, tick)
    if not natural:
        return "invalid_natural_stop_or_target"
    distance = (entry - natural["stoploss"]) / entry
    if strategy_id in WIDE_STOP_IDS and distance > 0.07 + 1e-10:
        return "natural_stop_exceeds_7pct"
    if strategy_id == native.PIVOT and distance + 1e-10 < 0.02:
        return "natural_stop_below_2pct"
    return "invalid_partial_profit_geometry"
