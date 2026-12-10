"""Read-only signal-price scenarios using the saved account's actual cost model."""

import math

from services import basket_paper_plan, execution_costs
from services.paper_admission_policy import validate


def preview(row, policy):
    policy = validate(policy)
    if row.get("status") != "candidate" or not row.get("signal_evidence"):
        raise ValueError("A qualifying saved setup is required for a cost estimate")
    raw = float(row["signal_close"])
    costs = policy["costs"]["swing"]
    entry = execution_costs.fill(raw, 1, costs, opening=True)
    budget = policy["capital"] * min(0.5, policy["max_capital_per_trade_percent"] / 100)
    plan = basket_paper_plan.plan_at_fill(
        {
            "policy_version": basket_paper_plan.VERSION,
            "signal_evidence": row["signal_evidence"],
            "planning_costs": costs,
            "planning_budget": budget,
        },
        entry,
    )
    risk_budget = policy["capital"] * policy["risk_per_trade_percent"] / 100
    stop_fill = execution_costs.fill(plan["stoploss"], 1, costs)
    per_share_risk = max(
        plan["sizing_distance"], entry - stop_fill
    ) + execution_costs.fee(entry + stop_fill, 1, costs)
    quantity = min(
        math.floor(budget / (entry + execution_costs.fee(entry, 1, costs))),
        math.floor(
            max(0, risk_budget - costs["overnight_delivery_exit_charge"])
            / per_share_risk
        ),
    )
    if quantity < (2 if (plan.get("annual") or plan.get("partial_exits")) else 1):
        raise ValueError("The allocation cannot fund the required whole shares")
    legs = (
        [
            (plan["partial_target"], quantity // 2),
            (plan["target2"], quantity - quantity // 2),
        ]
        if (plan.get("annual") or plan.get("partial_exits"))
        else [(plan["target2"], quantity)]
    )
    profit = [
        execution_costs.exit_economics(
            entry,
            target,
            qty,
            1,
            costs,
            entry_raw=raw,
            delivery_charge=costs["overnight_delivery_exit_charge"],
        )
        for target, qty in legs
    ]
    stop = execution_costs.exit_economics(
        entry,
        plan["stoploss"],
        quantity,
        1,
        costs,
        entry_raw=raw,
        delivery_charge=costs["overnight_delivery_exit_charge"],
    )
    return {
        "basis": "recorded_signal_close",
        "executable": False,
        "quantity": quantity,
        "allocation_limit": budget,
        "entry_after_slippage": entry,
        "entry_value_including_fees": quantity
        * (entry + execution_costs.fee(entry, 1, costs)),
        "profit_if_all_targets_fill": sum(leg["net_pnl"] for leg in profit),
        "loss_if_initial_stop_fills": stop["net_pnl"],
        "target_scenario_fees": sum(leg["transaction_costs"] for leg in profit),
        "target_scenario_slippage": sum(
            leg["slippage_impact_estimate"] for leg in profit
        ),
        "cost_model_version": costs["version"],
    }
