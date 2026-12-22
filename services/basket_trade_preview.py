"""Read-only signal-price scenarios using the saved account's actual cost model."""

import math

from services import basket_paper_plan, execution_costs
from services.paper_admission_policy import validate


def preview(row, policy):
    policy = validate(policy)
    if row.get("status") != "candidate" or not row.get("signal_evidence"):
        raise ValueError("A qualifying saved setup is required for a cost estimate")
    raw = float(row["signal_close"])
    from scanner import positional_paper

    key = row.get("strategy_id") or row["signal_evidence"].get("strategy_id")
    mode = (
        positional_paper.PROFILES[key]["mode"]
        if positional_paper.enabled() and key in positional_paper.IDS
        else "swing"
    )
    costs = policy["costs"][mode]
    entry = execution_costs.fill(raw, 1, costs, opening=True)
    budget = min(
        basket_paper_plan.FIXED_ALLOCATION,
        policy["capital"] * min(0.5, policy["max_capital_per_trade_percent"] / 100),
    )
    if (
        not positional_paper.risk_enabled()
        and (not positional_paper.enabled() or key == positional_paper.NETVOL)
    ) and budget + 1e-6 < basket_paper_plan.FIXED_ALLOCATION:
        raise ValueError("Account policy cannot fund the fixed 50,000 allocation")
    plan = basket_paper_plan.plan_at_fill(
        {
            "policy_version": basket_paper_plan.current_version(
                row.get("strategy_id")
                or row.get("signal_evidence", {}).get("strategy_id")
            ),
            "signal_evidence": row["signal_evidence"],
            "planning_costs": costs,
            "planning_budget": budget,
        },
        entry,
    )
    if positional_paper.enabled() and (
        key != positional_paper.NETVOL or positional_paper.risk_enabled()
    ):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from services.paper_admission_policy import admit

        estimate = admit(
            policy,
            plan=plan,
            score=100,
            confidence=100,
            now=datetime.now(ZoneInfo("Asia/Kolkata")),
            state={
                "symbol_open": False,
                "symbol_entered_today": False,
                "open_positions": 0,
                "daily_entries": 0,
                "daily_realized_loss": 0,
                "daily_realized_pnl": 0,
                "unrealized_pnl": 0,
                "equity": policy["capital"],
                "realized_pnl": 0,
                "committed": 0,
                "open_entry_fees": 0,
            },
        )
        quantity = estimate["quantity"]
        budget = estimate["allocation_budget"]
    else:
        quantity = math.floor(budget / (entry + execution_costs.fee(entry, 1, costs)))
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
