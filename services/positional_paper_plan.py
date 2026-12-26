"""Causal paper adapters for native VWMA and weekly NET VOLUME plans."""

import pandas as pd

from scanner import approved_strategies as approved
from scanner import netvol_ema_rsi_pivot as netvol
from scanner import positional_core
from scanner import positional_paper as scope
from scanner import positional_risk as risk_policy
from scanner import vwma_yearly as vwma

VERSION = scope.VERSION
SUPPORTED_VERSIONS = {
    scope.LEGACY_VERSION,
    risk_policy.PROFILE_VERSION,
    positional_core.PROFILE_VERSION,
    positional_core.FINAL_PROFILE,
}
CUSTOM_IDS = frozenset({scope.VWMA, scope.NETVOL})


def supported(plan):
    return (
        isinstance(plan, dict)
        and plan.get("policy_version") in SUPPORTED_VERSIONS
        and plan.get("strategy_id") in CUSTOM_IDS
    )


def at_fill(evidence, entry):
    key = evidence["strategy_id"]
    version = evidence.get("execution_profile")
    yearly_core = version in {
        positional_core.PROFILE_VERSION,
        positional_core.FINAL_PROFILE,
    }
    revised = yearly_core or version == risk_policy.PROFILE_VERSION
    risk_version = (
        positional_core.FINAL_VERSION
        if version == positional_core.FINAL_PROFILE
        else positional_core.VERSION
        if yearly_core
        else risk_policy.VERSION
    )
    if version not in SUPPORTED_VERSIONS or key not in scope.PROFILES:
        raise ValueError("An approved positional execution profile is required")
    row = pd.Series(evidence["row"], name=pd.Timestamp(evidence["signal_at"]))
    previous = pd.Series(evidence["previous"])
    if key in scope.EMA_IDS:
        context = approved.context_for(key, "positional", horizon="long_term")
        result = approved.evaluate(previous, row, context, key)
        if result["signal"] != "BUY":
            raise ValueError("The completed EMA signal no longer qualifies")
        plan = approved.plan_for(key, row, context, entry=entry)
        if not plan:
            raise ValueError("Actual price invalidates the EMA plan")
        return risk_policy.apply(plan, version=risk_version) if revised else plan
    if key == scope.NETVOL:
        result = netvol.signal_rows(
            previous, row, weekly=True, tick=0.05, strategy_id=key, yearly=yearly_core
        )
        plan = netvol.fill_plan(result["entry_plan"], entry, row["EMA_20"], weekly=True)
        if result["signal"] != "BUY" or not plan:
            raise ValueError("Actual price invalidates the completed weekly setup")
        plan.update(
            post_partial_stop=entry * netvol.PARTIAL_STOP_MULTIPLIER,
            stop_is_resting_order=True,
            annual=False,
            trailing=False,
            position_sizing="fixed_capital",
            fixed_allocation=50000.0,
        )
    elif key == scope.VWMA:
        from scanner.multi_strategy_engine import EvaluationContext

        context = EvaluationContext(mode="swing", interval="1d", tick_size=0.05)
        result = vwma.evaluate(previous, row, context)
        plan = vwma.entry_plan(row, entry=entry)
        if result["signal"] != "BUY" or not plan:
            raise ValueError("Actual price invalidates the completed VWMA setup")
        plan.update(
            stop_is_resting_order=False,
            annual=True,
            trailing=True,
            position_sizing="risk",
            profit_qualified=vwma.profit_confirmation(row),
        )
    else:
        raise ValueError("Unknown positional strategy")
    plan.update(
        strategy_id=key,
        policy_version=version,
        signal_evidence=evidence,
        mode=scope.PROFILES[key]["mode"],
        side="LONG",
        direction=1,
        capital_fraction_cap=0.5,
        initial_stop=plan["stoploss"],
        initial_stoploss=plan["stoploss"],
        partial_taken=False,
        partial_exits=plan.get("partial_target") is not None,
        last_candle_at=None,
    )
    return risk_policy.apply(plan, version=risk_version) if revised else plan


def prepare(frame, plan, now):
    if plan["strategy_id"] == scope.NETVOL:
        return netvol.prepare(
            frame,
            weekly=True,
            now=now,
            yearly=plan.get("policy_version")
            in {positional_core.PROFILE_VERSION, positional_core.FINAL_PROFILE},
        )
    return vwma.prepare_daily(frame, now=now)


def closed_exit(previous, row, plan):
    if plan["strategy_id"] == scope.NETVOL:
        return "NET_VOLUME_DISTRIBUTION_EXIT" if netvol.distribution_exit(row) else None
    plan["profit_qualified"] = vwma.profit_confirmation(row)
    checks = vwma.stop_conditions(
        previous, row, plan["stoploss"], vwma_confirmation=True
    )
    if checks["rsi_below_30_and_gap_down"]:
        return "RSI_GAP_CLOSE_CONFIRMED_EXIT"
    if checks["selling_volume_and_close_below_support"]:
        return "SELLING_VOLUME_SUPPORT_EXIT"
    from scanner.multi_strategy_engine import EvaluationContext

    result = vwma.evaluate(
        previous, row, EvaluationContext(mode="swing", interval="1d", tick_size=0.05)
    )
    if result.get("exit_triggered") or result.get("signal") == "EXIT":
        return "BEARISH_SETUP_EXIT"
    if plan["partial_taken"]:
        confirmed = plan["profit_qualified"]
        r2 = plan["second_target"]
        if row["high"] >= r2 and not (row["close"] > r2 and confirmed):
            return "R2_CLOSE_CONFIRMED_PROFIT"
        if confirmed:
            cleared = [
                value
                for name in ("R1", "R2")
                if (value := plan["pivot_levels"][name]) < row["close"]
            ]
            plan["stoploss"] = max([plan["stoploss"], *cleared])
    return None


def opening_exit(previous, current, plan):
    return plan["strategy_id"] == scope.VWMA and vwma.opening_gap_exit(
        previous, current, vwma_confirmation=True
    )


def targets_allowed(plan):
    return (
        not supported(plan)
        or plan["strategy_id"] != scope.VWMA
        or plan.get("profit_qualified") is True
    )
