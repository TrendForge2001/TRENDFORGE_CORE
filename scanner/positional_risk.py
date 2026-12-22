"""Frozen controls for new owner-selected forward-paper entries."""

VERSION = "positional-paper-risk-v2"
PROFILE_VERSION = "selected-positional-paper-v2-risk"
RISK_FRACTION = 0.005
SIZING_FLOOR = 0.035
CAPITAL_FRACTION = 0.333
MIN_ENTRY_PRICE = 100.0


def active(plan):
    return isinstance(plan, dict) and plan.get("risk_policy_version") == VERSION


def apply(plan):
    """Keep the structural stop and native exits; constrain quantity separately."""
    out = dict(plan)
    risk = out["direction"] * (out["entry"] - out["stoploss"])
    if risk <= 0:
        raise ValueError("A positive natural structural stop is required")
    out.update(
        risk_policy_version=VERSION,
        position_sizing="risk",
        strategy_risk_fraction=RISK_FRACTION,
        capital_fraction_cap=CAPITAL_FRACTION,
        sizing_distance=max(risk, out["entry"] * SIZING_FLOOR),
    )
    out.pop("fixed_allocation", None)
    return out


def controls():
    return {
        "version": VERSION,
        "risk_fraction": RISK_FRACTION,
        "sizing_floor": SIZING_FLOOR,
        "capital_fraction_cap": CAPITAL_FRACTION,
        "minimum_entry_price": MIN_ENTRY_PRICE,
        "regime_rule": "NIFTY 50 completed daily close >= EMA50 and RSI14 >= 48",
        "missing_regime_data": "block_new_entries",
        "structural_stops": "unchanged_no_clamping",
        "profit_targets": "native_strategy_levels",
    }
