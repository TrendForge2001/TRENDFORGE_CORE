"""Explicit research experiment; never changes approved paper entry plans."""

import math

PROFILE = "nifty50-swing-loss-controls-v1"
STRATEGIES = frozenset(
    {
        "tf_ema20_50_bullish_pivot",
        "tf_swing_vwma9_26_rsi_volume",
        "tf_swing_ema20_50_rsi_volume",
    }
)


def apply(plan, *, strategy_id, entry, fee_rate, slippage_rate):
    """Return a copied protected plan, or an explicit fill-time rejection.

    The 3.5% floor reduces quantity; it does not move the structural stop.
    Reward/risk uses this effective sizing risk plus modeled round-trip costs.
    """
    if strategy_id not in STRATEGIES:
        raise ValueError("Loss controls support only the three long swing strategies")
    stop = plan["stoploss"]
    if not all(math.isfinite(x) for x in (entry, stop, fee_rate, slippage_rate)):
        return None, "invalid_loss_control_inputs"
    if (
        entry <= 0
        or not 0 < stop < entry
        or not 0 <= fee_rate <= 0.1
        or not 0 <= slippage_rate <= 0.1
    ):
        return None, "invalid_loss_control_inputs"
    if (entry - stop) / entry < 0.02 - 1e-12:
        return None, "structural_stop_below_2pct"
    effective = max(entry - stop, entry * 0.035)
    stop_fill = stop * (1 - slippage_rate)
    sizing_risk = max(effective, entry - stop_fill) + fee_rate * (entry + stop_fill)
    if strategy_id == "tf_ema20_50_bullish_pivot":
        target = plan.get("target2")
        if target is None or not math.isfinite(target) or target <= entry:
            return None, "missing_directional_target"
        target_fill = target * (1 - slippage_rate)
        reward = target_fill - entry - fee_rate * (entry + target_fill)
        if reward + entry * 1e-12 < 1.5 * sizing_risk:
            return None, "net_target_room_below_1_5r"
    return {
        **plan,
        "stop_is_resting_order": True,
        "loss_control_profile": PROFILE,
        "sizing_risk_per_share": sizing_risk,
    }, None
