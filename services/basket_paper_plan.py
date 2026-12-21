"""Versioned paper-only exit rules for the daily EMA/pivot basket."""

import itertools

from scanner.paper_scope import EXPANSION_IDS
from scanner.vwma_yearly import entry_plan, participation, stop_conditions

STRATEGY_ID = "tf_ema20_50_yearly_pivot_basket"
ACTIVE_STRATEGY_ID = "tf_netvol_ema_rsi_pivot"
STRATEGY_IDS = {STRATEGY_ID, ACTIVE_STRATEGY_ID, "tf_netvol_long_term"}
NAME = "Short Term NET VOLUME"
LEGACY_VERSION = "ema-yearly-pivot-basket-paper-v1"
S1_VERSION = "ema-yearly-pivot-basket-paper-v2-s1"
OPEN_BANDS_VERSION = "ema-yearly-pivot-basket-paper-v3-open-bands"
NET_VOLUME_V4 = "ema-net-volume-pivot-basket-paper-v4"
NET_VOLUME_V5 = "ema-net-volume-pivot-basket-paper-v5"
NET_VOLUME_V6 = "ema-net-volume-pivot-basket-paper-v6-nifty500"
NET_VOLUME_V7 = "ema-net-volume-pivot-basket-paper-v7-fixed-50000"
NET_VOLUME_V8 = "net-volume-basket-paper-v8-monthly-yearly"
VERSION = "net-volume-basket-paper-v9-s2-s3-stops"
EXPANSION_VERSION = "scanner-expansion-paper-v1-fixed-50000"
FIXED_ALLOCATION = 50_000.0

STRATEGY_IDS |= EXPANSION_IDS
NET_VOLUME_VERSIONS = {
    NET_VOLUME_V4,
    NET_VOLUME_V5,
    NET_VOLUME_V6,
    NET_VOLUME_V7,
    NET_VOLUME_V8,
    VERSION,
}
SUPPORTED_VERSIONS = {
    LEGACY_VERSION,
    S1_VERSION,
    OPEN_BANDS_VERSION,
    *NET_VOLUME_VERSIONS,
    EXPANSION_VERSION,
}


def legacy_plan_at_fill(source, price):
    levels = source["pivot_levels"]
    row = {f"FIB_YEAR_{name}": value for name, value in levels.items()}
    plan = entry_plan(row, entry=price)
    if (
        not plan
        or source["entry_pivot"] not in levels.values()
        or not 0 < source["entry_pivot"] < price
        or (plan["partial_target"] - price) / plan["risk_per_share"] < 2
    ):
        raise ValueError("The paper fill must leave at least 2R to yearly R1")
    return {
        **plan,
        "strategy_id": STRATEGY_ID,
        "entry_order_type": "MARKET_QUOTE",
        "entry_pivot": source["entry_pivot"],
        "policy_version": LEGACY_VERSION,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": True,
        "trailing": True,
        "initial_stop": plan["stoploss"],
        "initial_stoploss": plan["stoploss"],
        "partial_taken": False,
        "last_candle_at": None,
    }


def s1_plan_at_fill(source, price):
    if source.get("policy_version") == LEGACY_VERSION:
        return legacy_plan_at_fill(source, price)
    from scanner.portfolio_policy import number

    levels = {
        name: number(source["pivot_levels"].get(name))
        for name in ("S3", "S2", "S1", "P", "R1", "R2", "R3")
    }
    price = number(price)
    s1, pivot, r1 = (levels[name] for name in ("S1", "P", "R1"))
    if (
        price is None
        or None in (s1, pivot, r1)
        or not 0 < s1 < pivot < r1
        or not s1 <= price < r1
    ):
        raise ValueError("Fill must be at or above yearly S1 and below R1")
    support_name = next(
        (
            name
            for name in ("S2", "S3")
            if levels[name] is not None and 0 < levels[name] < s1
        ),
        None,
    )
    if support_name is None:
        raise ValueError("A valid yearly S2 or S3 stop is required")
    anchor_name = "S1" if price < pivot else "P"
    names = ("P", "R1", "R1") if anchor_name == "S1" else ("R1", "R2", "R3")
    targets = [levels[name] for name in names]
    if (
        any(value is None for value in targets)
        or not price < targets[0] <= targets[1] <= targets[2]
    ):
        raise ValueError("Ordered yearly targets above the actual fill are required")
    stop = levels[support_name]
    risk = price - stop
    return {
        "strategy_id": STRATEGY_ID,
        "policy_version": S1_VERSION,
        "entry": price,
        "entry_trigger": price,
        "entry_order_type": "MARKET_QUOTE",
        "entry_pivot": levels[anchor_name],
        "entry_pivot_name": anchor_name,
        "stoploss": stop,
        "initial_stop": stop,
        "initial_stoploss": stop,
        "stop_reference_name": support_name,
        "conditional_stop_reference": stop,
        "stop_is_resting_order": True,
        "partial_target": targets[0],
        "second_target": targets[1],
        "target2": targets[2],
        "partial_target_name": names[0],
        "second_target_name": names[1],
        "final_target_name": names[2],
        "pivot_levels": levels,
        "risk_per_share": risk,
        "reward_risk": (targets[2] - price) / risk,
        "risk_reward": f"1:{(targets[2] - price) / risk:.2f}",
        "position_sizing": "equal_capital",
        "capital_fraction_cap": 0.5,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": True,
        "trailing": True,
        "partial_taken": False,
        "last_candle_at": None,
    }


def plan_at_fill(source, price):
    """Price chooses targets; yearly S1/R1 are never entry eligibility gates."""
    from services import positional_paper_plan

    if (
        source.get("signal_evidence", {}).get("execution_profile")
        == positional_paper_plan.VERSION
    ):
        return positional_paper_plan.at_fill(source["signal_evidence"], price)
    if source.get("policy_version") == EXPANSION_VERSION:
        return expansion_plan(source["signal_evidence"], price)
    if source.get("policy_version") in NET_VOLUME_VERSIONS:
        return net_volume_plan(
            source["signal_evidence"], price, source["policy_version"]
        )
    if source.get("policy_version") in {LEGACY_VERSION, S1_VERSION}:
        return s1_plan_at_fill(source, price)
    from scanner.portfolio_policy import number

    levels = {
        name: number(source["pivot_levels"].get(name))
        for name in ("S3", "S2", "S1", "P", "R1", "R2", "R3")
    }
    price = number(price)
    if price is None or price <= 0:
        raise ValueError("A positive actual fill is required")
    support_name = next(
        (
            name
            for name in ("S2", "S3")
            if levels[name] is not None and 0 < levels[name] < price
        ),
        None,
    )
    if support_name is None:
        raise ValueError("No positive yearly S2/S3 stop below the actual fill")
    available = [
        (name, levels[name])
        for name in ("S3", "S2", "S1", "P", "R1", "R2", "R3")
        if levels[name] is not None and levels[name] > price
    ]
    if not available:
        raise ValueError("No yearly profit target above the actual fill")
    if any(a[1] >= b[1] for a, b in itertools.pairwise(available)):
        raise ValueError("Yearly profit targets must be distinct and ordered")
    import math
    import os

    from services import execution_costs

    costs = source.get("planning_costs") or execution_costs.model("swing")
    execution_costs.validate(costs)
    budget = number(
        source.get(
            "planning_budget",
            float(os.getenv("TRENDFORGE_PAPER_CAPITAL", "100000")) * 0.5,
        )
    )
    if budget is None or budget <= 0:
        raise ValueError("A positive planning allocation is required")
    quantity = math.floor(budget / (price + execution_costs.fee(price, 1, costs)))
    if quantity < 1:
        raise ValueError("The planning allocation cannot buy one whole share")
    viable = [
        (name, value)
        for name, value in available
        if execution_costs.viable_target(
            price, value, 1, quantity, costs, delivery=True
        )
    ]
    # A planned half exit must pay its own proportional fees and delivery charge.
    while (
        len(viable) > 1
        and quantity >= 2
        and not execution_costs.viable_target(
            price, viable[0][1], 1, quantity // 2, costs, delivery=True
        )
    ):
        viable.pop(0)
    if not viable:
        raise ValueError("No higher yearly pivot target covers modeled trading costs")
    chosen = viable[:2] if quantity >= 2 else viable[:1]
    partial = len(chosen) > 1
    first_name, first = chosen[0]
    final_name, final = chosen[-1]
    next_name, next_target = chosen[1] if partial else (None, None)
    anchors = [
        (name, value)
        for name, value in levels.items()
        if value is not None and 0 < value <= price
    ]
    anchor_name, anchor = max(anchors, key=lambda item: item[1])
    stop = levels[support_name]
    risk = price - stop
    return {
        "strategy_id": STRATEGY_ID,
        "policy_version": OPEN_BANDS_VERSION,
        "entry": price,
        "entry_trigger": price,
        "entry_order_type": "MARKET_QUOTE",
        "entry_pivot": anchor,
        "entry_pivot_name": anchor_name,
        "stoploss": stop,
        "initial_stop": stop,
        "initial_stoploss": stop,
        "stop_reference_name": support_name,
        "conditional_stop_reference": stop,
        "stop_is_resting_order": True,
        "partial_target": first if partial else None,
        "second_target": next_target,
        "target2": final,
        "partial_target_name": first_name if partial else None,
        "second_target_name": next_name,
        "final_target_name": final_name,
        "pivot_levels": levels,
        "risk_per_share": risk,
        "reward_risk": (final - price) / risk,
        "risk_reward": f"1:{(final - price) / risk:.2f}",
        "planning_costs": costs,
        "planning_budget": budget,
        "position_sizing": "equal_capital",
        "capital_fraction_cap": 0.5,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": partial,
        "trailing": partial,
        "partial_taken": False,
        "last_candle_at": None,
    }


def net_volume_plan(evidence, price, version):
    from scanner.netvol_ema_rsi_pivot import (
        PARTIAL_STOP_MULTIPLIER,
        fill_plan,
        parameters,
        signal_rows,
    )

    strategy_id = (
        evidence.get("strategy_id", ACTIVE_STRATEGY_ID)
        if version in {NET_VOLUME_V8, VERSION}
        else ACTIVE_STRATEGY_ID
    )
    row = evidence["row"]
    result = signal_rows(
        evidence["previous"],
        row,
        weekly=False,
        tick=0.05,
        strategy_id=strategy_id,
        legacy_yearly=version not in {NET_VOLUME_V8, VERSION},
        legacy_stop=version != VERSION,
    )
    plan = fill_plan(
        result["entry_plan"],
        price,
        row[f"EMA_{parameters(strategy_id)[0]}"],
        weekly=False,
    )
    if not plan:
        raise ValueError("Price invalidates the Net Volume pivot or 1.5R entry")
    partial = plan["partial_target"] is not None
    return {
        **plan,
        "strategy_id": strategy_id
        if version in {NET_VOLUME_V6, NET_VOLUME_V7, NET_VOLUME_V8, VERSION}
        else STRATEGY_ID,
        "policy_version": version,
        "post_partial_stop": price * PARTIAL_STOP_MULTIPLIER
        if partial
        and version
        in {NET_VOLUME_V5, NET_VOLUME_V6, NET_VOLUME_V7, NET_VOLUME_V8, VERSION}
        else None,
        "signal_evidence": evidence,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": False,
        "partial_exits": partial,
        "trailing": False,
        "partial_taken": False,
        "last_candle_at": None,
        "initial_stop": plan["stoploss"],
        "initial_stoploss": plan["stoploss"],
        "stop_is_resting_order": True,
        "capital_fraction_cap": 0.5,
        **(
            {"position_sizing": "fixed_capital", "fixed_allocation": FIXED_ALLOCATION}
            if version in {NET_VOLUME_V7, NET_VOLUME_V8, VERSION}
            else {}
        ),
    }


def closed_exit(previous, candle, plan):
    if plan.get("policy_version") == EXPANSION_VERSION:
        return None  # Static native protective stop and full target.
    if plan.get("policy_version") in NET_VOLUME_VERSIONS:
        from scanner.netvol_ema_rsi_pivot import distribution_exit

        return (
            "NET_VOLUME_DISTRIBUTION_EXIT"
            if distribution_exit(
                candle,
                strategy_id=plan.get("strategy_id")
                if plan.get("strategy_id") == "tf_netvol_long_term"
                else ACTIVE_STRATEGY_ID,
            )
            else None
        )
    close = candle["close"]
    checks = stop_conditions(previous, candle, plan["stoploss"])
    if checks["rsi_below_30_and_gap_down"]:
        return "RSI_GAP_CLOSE_CONFIRMED_EXIT"
    if checks["selling_volume_and_close_below_support"]:
        return "SELLING_VOLUME_SUPPORT_EXIT"
    if plan.get("policy_version") == OPEN_BANDS_VERSION and plan["partial_taken"]:
        if candle["high"] >= plan["second_target"] and not (
            close > plan["second_target"] and participation(candle)
        ):
            return plan["second_target_name"] + "_CLOSE_CONFIRMED_PROFIT"
        if participation(candle):
            cleared = [
                value
                for value in (plan["partial_target"], plan["second_target"])
                if value < close
            ]
            plan["stoploss"] = max([plan["stoploss"], *cleared])
        return None
    if plan["partial_taken"]:
        confirmed = participation(candle)
        r2 = plan["second_target"]
        if candle["high"] >= r2 and not (close > r2 and confirmed):
            return (
                "R1_CLOSE_CONFIRMED_PROFIT"
                if plan.get("entry_pivot_name") == "S1"
                else "R2_CLOSE_CONFIRMED_PROFIT"
            )
        if confirmed:
            cleared = [
                plan["pivot_levels"][name]
                for name in (
                    ("P", "R1")
                    if plan.get("entry_pivot_name") == "S1"
                    else ("R1", "R2")
                )
                if close > plan["pivot_levels"][name]
            ]
            plan["stoploss"] = max([plan["stoploss"], *cleared])
    return None


def current_version(strategy_id):
    from scanner import positional_paper
    from scanner.approved_strategies import VERSION as APPROVED_VERSION

    if positional_paper.enabled() and strategy_id in positional_paper.IDS:
        return (
            APPROVED_VERSION
            if strategy_id in positional_paper.EMA_IDS
            else positional_paper.VERSION
        )
    return EXPANSION_VERSION if strategy_id in EXPANSION_IDS else VERSION


def scope_version():
    from scanner import positional_paper
    from scanner.paper_scope import all_enabled

    if positional_paper.enabled():
        return positional_paper.VERSION
    return EXPANSION_VERSION if all_enabled() else VERSION


def expansion_plan(evidence, price):
    from scanner import expansion_setups as rules

    key = evidence["strategy_id"]
    if key not in EXPANSION_IDS:
        raise ValueError("Unsupported paper strategy")
    signal = rules.evaluate(evidence["previous"], evidence["row"], key, 0.05)
    if signal["signal"] != "BUY":
        raise ValueError("Recorded completed candle does not qualify")
    plan = rules.plan(evidence["row"], key, price, 0.05)
    if not plan:
        raise ValueError("Actual fill invalidates native stop or target")
    return {
        **plan,
        "strategy_id": key,
        "signal_evidence": evidence,
        "policy_version": EXPANSION_VERSION,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": False,
        "partial_exits": False,
        "trailing": False,
        "partial_taken": False,
        "last_candle_at": None,
        "entry_order_type": "MARKET_QUOTE",
        "initial_stop": plan["stoploss"],
        "initial_stoploss": plan["stoploss"],
        "capital_fraction_cap": 0.5,
        "position_sizing": "fixed_capital",
        "fixed_allocation": FIXED_ALLOCATION,
    }
