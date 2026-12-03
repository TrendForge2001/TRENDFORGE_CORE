"""Validate durable fill-cost evidence independently of admission services."""

import math

from execution import costs as execution_costs


def economics(plan, entry):
    value = plan.get("execution_economics") if isinstance(plan, dict) else None
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {
        "costs",
        "entry_raw_price",
        "entry_fill_price",
        "entry_fee_per_share",
        "admission_policy_hash",
    }:
        raise ValueError("Invalid paper execution-cost evidence")
    costs = execution_costs.validate(value["costs"])
    if (
        not isinstance(value["admission_policy_hash"], str)
        or len(value["admission_policy_hash"]) != 64
    ):
        raise ValueError("Invalid admission evidence")
    for name in ("entry_raw_price", "entry_fill_price", "entry_fee_per_share"):
        if (
            type(value[name]) not in (int, float)
            or not math.isfinite(value[name])
            or (value[name] < 0 if name == "entry_fee_per_share" else value[name] <= 0)
        ):
            raise ValueError("Invalid entry cost")
    expected = execution_costs.fill(
        value["entry_raw_price"], plan["direction"], costs, opening=True
    )
    if (
        not math.isclose(entry, expected, abs_tol=1e-7)
        or not math.isclose(entry, value["entry_fill_price"], abs_tol=1e-7)
        or not math.isclose(
            value["entry_fee_per_share"],
            execution_costs.fee(entry, 1, costs),
            abs_tol=1e-7,
        )
    ):
        raise ValueError("Paper fill and cost evidence disagree")
    return value
