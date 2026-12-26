"""Frozen controls for new owner-selected forward-paper entries."""

from scanner import positional_core

VERSION = "positional-paper-risk-v2"
SUPPORTED_VERSIONS = {VERSION, positional_core.VERSION, positional_core.FINAL_VERSION}
PROFILE_VERSION = "selected-positional-paper-v2-risk"
RISK_FRACTION = 0.005
SIZING_FLOOR = 0.035
CAPITAL_FRACTION = 0.333
MIN_ENTRY_PRICE = 100.0


def active(plan):
    return (
        isinstance(plan, dict) and plan.get("risk_policy_version") in SUPPORTED_VERSIONS
    )


def fraction(plan):
    return (
        0.02
        if (
            plan.get("risk_policy_version") == positional_core.FINAL_VERSION
            and plan.get("strategy_id") in positional_core.FLAGSHIPS
        )
        or (
            plan.get("risk_policy_version") == positional_core.VERSION
            and plan.get("strategy_id") == positional_core.PRIMARY
        )
        else RISK_FRACTION
    )


def apply(plan, *, version=VERSION):
    """Keep the structural stop and native exits; constrain quantity separately."""
    if version not in SUPPORTED_VERSIONS:
        raise ValueError("Unknown frozen paper risk policy")
    out = {**plan, "risk_policy_version": version}
    risk = out["direction"] * (out["entry"] - out["stoploss"])
    if risk <= 0:
        raise ValueError("A positive natural structural stop is required")
    out.update(
        risk_policy_version=version,
        position_sizing="risk",
        strategy_risk_fraction=fraction(out),
        capital_fraction_cap=CAPITAL_FRACTION,
        sizing_distance=max(risk, out["entry"] * SIZING_FLOOR),
    )
    out.pop("fixed_allocation", None)
    return out


def controls():
    return {
        "version": positional_core.risk_version()
        if positional_core.enabled()
        else VERSION,
        "primary_strategy_id": positional_core.PRIMARY
        if positional_core.enabled()
        else None,
        "strategy_risk_fractions": (
            dict.fromkeys(positional_core.FLAGSHIPS, 0.02)
            if positional_core.finalized()
            else {
                positional_core.PRIMARY: 0.02,
                positional_core.MEDIUM: 0.005,
                positional_core.NETVOL: 0.005,
                "tf_daily_vwma20_50_rsi_fibonacci_yearly": 0.005,
            }
            if positional_core.enabled()
            else None
        ),
        "risk_fraction": RISK_FRACTION,
        "sizing_floor": SIZING_FLOOR,
        "capital_fraction_cap": CAPITAL_FRACTION,
        "minimum_entry_price": MIN_ENTRY_PRICE,
        "regime_rule": "NIFTY 50 completed daily close >= EMA50 and RSI14 >= 48",
        "missing_regime_data": "block_new_entries",
        "structural_stops": "unchanged_no_clamping",
        "profit_targets": "native_strategy_levels",
    }
