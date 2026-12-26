"""Validate and advance durable approved-rule paper plans without broker access."""

import math
from copy import deepcopy

import pandas as pd

from scanner import approved_strategies as rules
from services import basket_paper_plan as basket
from services import positional_paper_plan as positional


def is_approved(plan):
    return isinstance(plan, dict) and (
        positional.supported(plan)
        or plan.get("policy_version") in rules.SUPPORTED_VERSIONS
        or (
            plan.get("policy_version") in basket.SUPPORTED_VERSIONS
            and plan.get("strategy_id") in basket.STRATEGY_IDS
        )
    )


def from_signal(key, plan, entry):
    if not is_approved(plan) or plan.get("strategy_id") != key:
        raise ValueError("Approved rule execution plan required")
    if positional.supported(plan):
        return positional.at_fill(plan["signal_evidence"], entry)
    if key in basket.STRATEGY_IDS:
        return basket.plan_at_fill(plan, entry)
    source = plan.get("signal_evidence")
    if not isinstance(source, dict) or not source.get("signal_at"):
        raise ValueError("Completed signal evidence required")
    row = pd.Series(source, name=pd.Timestamp(source["signal_at"]))
    context = rules.context_for(
        key,
        plan.get("mode"),
        horizon=plan.get("horizon"),
        tick_size=plan.get("tick_size_assumption"),
        policy_version=plan["policy_version"],
    )
    result = rules.plan_for(key, row, context, entry=entry)
    if not result:
        raise ValueError("Actual quote invalidates the approved reference or target")
    from scanner import positional_risk

    return (
        positional_risk.apply(result, version=plan["risk_policy_version"])
        if positional_risk.active(plan)
        else result
    )


def validate(key, plan, *, entry, stop, target, mode, restoring=False):
    from scanner import positional_paper
    from services.approved_admission import economics

    if not restoring and positional_paper.enabled() and key not in positional_paper.IDS:
        raise ValueError("New paper entries require a selected positional strategy")
    from scanner import positional_core, positional_risk

    expected_risk_version = (
        positional_core.risk_version()
        if positional_core.enabled()
        else positional_risk.VERSION
    )
    if (
        not restoring
        and positional_paper.risk_enabled()
        and (
            not positional_risk.active(plan)
            or plan.get("risk_policy_version") != expected_risk_version
        )
    ):
        raise ValueError("New entries require the current risk-based paper policy")
    is_custom = positional.supported(plan)
    is_basket = key in basket.STRATEGY_IDS or is_custom
    current_version = (
        positional.VERSION
        if is_custom
        else basket.current_version(key)
        if is_basket
        else rules.VERSION
    )
    if not restoring and (
        not isinstance(plan, dict) or plan.get("policy_version") != current_version
    ):
        raise ValueError("New entries require the current approved policy version")
    if not restoring and not is_basket:
        from scanner.strategy_scope import require_entry_scope

        require_entry_scope(key, mode=mode, horizon=plan.get("horizon"))
    economics(plan, entry)
    expected = from_signal(key, plan, entry)
    if mode != expected["mode"] or (not is_basket and rules.exit_only(key, mode)):
        raise ValueError("Approved paper direction or mode mismatch")
    for field in (
        "risk_policy_version",
        "position_sizing",
        "entry_pivot_name",
        "stop_reference_name",
        "partial_target_name",
        "second_target_name",
        "final_target_name",
        "side",
        "direction",
        "annual",
        "stop_is_resting_order",
        "trailing",
        "partial_exits",
        "move_stop_to_breakeven",
        "research_only",
        "bearish_exit_policy",
    ):
        if plan.get(field) != expected.get(field):
            raise ValueError("Approved paper plan policy mismatch")
    for field in (
        "post_partial_stop",
        "sizing_distance",
        "strategy_risk_fraction",
        "capital_fraction_cap",
        "initial_stop",
        "initial_stoploss",
        "partial_target",
        "second_target",
        "anchor_level",
        "target2",
    ):
        value, reference = plan.get(field), expected.get(field)
        if (value is None) != (reference is None) or (
            reference is not None
            and not math.isclose(float(value), float(reference), abs_tol=1e-6)
        ):
            raise ValueError("Approved paper frozen levels mismatch")
    if plan.get("pivot_levels") != expected.get("pivot_levels") or plan.get(
        "entry_pivots"
    ) != expected.get("entry_pivots"):
        raise ValueError("Approved paper frozen pivots mismatch")
    if not math.isclose(target, expected.get("target2") or 0.0, abs_tol=1e-6):
        raise ValueError("Approved paper target mismatch")
    initial = expected["initial_stop"]
    if expected["direction"] * (stop - initial) < -1e-6 or (
        not restoring and not math.isclose(stop, initial, abs_tol=1e-6)
    ):
        raise ValueError("Approved paper reference must never widen")
    if not math.isclose(float(plan.get("stoploss", 0)), stop, abs_tol=1e-6):
        raise ValueError("Approved paper active reference mismatch")
    if type(plan.get("partial_taken")) is not bool or (
        not restoring and plan["partial_taken"]
    ):
        raise ValueError("Invalid approved partial state")
    if plan.get("last_candle_at"):
        pd.Timestamp(plan["last_candle_at"])
    if plan.get("trail_ema") is not None and rules.number(plan["trail_ema"]) is None:
        raise ValueError("Invalid approved EMA trail")
    return deepcopy(plan)


def advance(runtime, symbol, previous, row):
    """Persist state before a fresh-quote close; retry a pending exit after errors."""
    with runtime._state_lock:
        position = runtime.portfolio.positions.get(symbol)
        if position is None or not is_approved(position.paper_plan):
            return None
        plan = deepcopy(position.paper_plan)
        if plan.get("pending_exit_reason"):
            return plan["pending_exit_reason"]
        stamp = pd.Timestamp(row.name)
        stamp = (
            stamp.tz_localize("Asia/Kolkata")
            if stamp.tzinfo is None
            else stamp.tz_convert("Asia/Kolkata")
        )
        entered = pd.Timestamp(position.entry_at)
        entered = (
            entered.tz_localize("Asia/Kolkata")
            if entered.tzinfo is None
            else entered.tz_convert("Asia/Kolkata")
        )
        if stamp.date() < entered.date() or (
            position.trade_mode == "intraday"
            and stamp + pd.Timedelta(minutes=15) <= entered
        ):
            return None
        if plan.get("last_candle_at") and stamp <= pd.Timestamp(plan["last_candle_at"]):
            return None
        plan["stoploss"] = position.stoploss
        if positional.supported(plan):
            reason = positional.closed_exit(previous, row, plan)
        elif position.strategy_id in basket.STRATEGY_IDS:
            reason = basket.closed_exit(previous, row, plan)
        else:
            context = rules.context_for(
                position.strategy_id,
                position.trade_mode,
                horizon=plan["horizon"],
                tick_size=plan["tick_size_assumption"],
                policy_version=plan["policy_version"],
            )
            plan["entry_at"] = (
                entered.normalize().isoformat()
                if context.interval == "1d"
                else entered.isoformat()
            )
            reason = rules.closed_exit(previous, row, plan, context)
        plan["last_candle_at"] = stamp.isoformat()
        if reason:
            plan["pending_exit_reason"] = reason
        runtime.trades.update_paper_plan(
            runtime._trade_ids[symbol], plan, plan["stoploss"]
        )
        position.paper_plan, position.stoploss = plan, plan["stoploss"]
        return reason


def observe_opening(runtime, symbol, previous, current):
    """Opening-gap evidence needs only prior closed indicators and the new open."""
    with runtime._state_lock:
        position = runtime.portfolio.positions.get(symbol)
        if position is None or not is_approved(position.paper_plan):
            return None
        plan = deepcopy(position.paper_plan)
        if plan.get("pending_exit_reason"):
            return plan["pending_exit_reason"]
        if pd.Timestamp(current.name).date() < pd.Timestamp(position.entry_at).date():
            return None
        opening_exit = (
            positional.opening_exit(previous, current, plan)
            if positional.supported(plan)
            else plan.get("policy_version")
            not in (basket.NET_VOLUME_VERSIONS | {basket.EXPANSION_VERSION})
            and rules.opening_exit(previous, current, plan)
        )
        if opening_exit:
            plan["pending_exit_reason"] = "RSI_GAP_OPEN_EXIT"
            runtime.trades.update_paper_plan(
                runtime._trade_ids[symbol], plan, position.stoploss
            )
            position.paper_plan = plan
            return plan["pending_exit_reason"]
        return None
