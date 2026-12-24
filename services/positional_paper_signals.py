"""Four strategy signals sharing one observed daily-history fetch per symbol."""

import pandas as pd

from indicators.approved_strategies import add_native
from indicators.yearly_fibonacci import annual_levels, attach_levels
from scanner import approved_strategies as approved
from scanner import netvol_ema_rsi_pivot as netvol
from scanner import positional_core
from scanner import positional_paper as profiles
from scanner import vwma_yearly as vwma
from scanner.portfolio_policy import number
from services import positional_paper_plan as plans
from services.trading_calendar import next_session


def values(row):
    return {
        key: number(value) if not isinstance(value, (list, tuple, dict)) else value
        for key, value in row.items()
    }


def evaluate(bars, symbol, *, strategy_id, now, nifty50):
    keys = sorted(profiles.IDS) if strategy_id == "all" else [strategy_id]
    if not set(keys) <= profiles.IDS:
        raise ValueError("Choose one of the four selected positional strategies")
    variants = []
    enriched = None
    for key in keys:
        profile = profiles.PROFILES[key]
        if key in profiles.EMA_IDS and symbol not in nifty50:
            continue
        try:
            if key == profiles.NETVOL:
                frame = netvol.prepare(
                    bars,
                    weekly=True,
                    now=now,
                    yearly=positional_core.weekly_yearly(key),
                )
                if len(frame) < 51:
                    raise ValueError("Weekly EMA warm-up unavailable")
                signal_day = bars.loc[bars.index <= frame.index[-1]].index[-1].date()
                if now.date() != next_session(signal_day):
                    variants.append(
                        {
                            "strategy_id": key,
                            "status": "wait",
                            "reason": "Weekly entry requires the next trading session",
                        }
                    )
                    continue
                result = netvol.signal(
                    frame,
                    weekly=True,
                    tick=0.05,
                    yearly=positional_core.weekly_yearly(key),
                )
            elif key == profiles.VWMA:
                from scanner.multi_strategy_engine import EvaluationContext

                frame = vwma.prepare_daily(bars, now=now)
                result = vwma.evaluate(
                    frame.iloc[-2],
                    frame.iloc[-1],
                    EvaluationContext(mode="swing", interval="1d", tick_size=0.05),
                )
            else:
                if enriched is None:
                    enriched = attach_levels(add_native(bars), annual_levels(bars))
                frame = enriched
                context = approved.context_for(key, "positional", horizon="long_term")
                result = approved.evaluate(frame.iloc[-2], frame.iloc[-1], context, key)
            if result.get("signal") != "BUY":
                variants.append(
                    {
                        "strategy_id": key,
                        "status": "wait",
                        "reason": "Completed strategy conditions not met",
                    }
                )
                continue
            evidence = {
                "execution_profile": profiles.VERSION,
                "strategy_id": key,
                "signal_at": frame.index[-1].isoformat(),
                "row": values(frame.iloc[-1]),
                "previous": values(frame.iloc[-2]),
            }
            if key == profiles.NETVOL:
                evidence["observed_signal_session"] = signal_day.isoformat()
            price = float(frame.close.iloc[-1])
            plan = plans.at_fill(evidence, price)
            first = plan.get("partial_target") or plan.get("target2")
            risk = price - plan["stoploss"]
            variants.append(
                {
                    "strategy_id": key,
                    "rsi": number(frame.iloc[-1].get("RSI_WILDER_14")),
                    "ema20": number(frame.iloc[-1].get("EMA_20")),
                    "ema50": number(frame.iloc[-1].get("EMA_50")),
                    "ema100": number(frame.iloc[-1].get("EMA_100")),
                    "volume": number(frame.iloc[-1].get("volume")),
                    "volume_ma20": number(
                        frame.iloc[-1].get(
                            "VOL_SMA_20_PREV", frame.iloc[-1].get("VOL_SMA_20")
                        )
                    ),
                    "status": "candidate",
                    "signal_close": price,
                    "entry": price,
                    "exit": first,
                    "final_exit": plan.get("target2"),
                    "stop_reference": plan["stoploss"],
                    "first_target_r": (first - price) / risk if first else 0,
                    "signal_evidence": evidence,
                    "execution_mode": profile["mode"],
                    "execution_interval": profile["interval"],
                    "strategy_universe": profile["universe"],
                }
            )
        except (ValueError, TypeError, KeyError, IndexError):
            variants.append(
                {
                    "strategy_id": key,
                    "status": "unavailable",
                    "reason": "Completed indicator or pivot history unavailable",
                }
            )
    candidates = [row for row in variants if row["status"] == "candidate"]
    primary = (
        max(candidates, key=lambda row: row["first_target_r"])
        if candidates
        else (variants[0] if variants else {"status": "wait"})
    )
    return {
        **primary,
        "strategy_candidates": candidates,
        "strategy_evaluations": variants,
    }


def entry_blocker(key, symbol, evidence, now):
    if not profiles.enabled():
        return None
    if key not in profiles.IDS:
        return "strategy_not_in_selected_positional_scope"
    if key in profiles.EMA_IDS:
        from providers.stock_list_catalog import operational_catalog

        try:
            rows = operational_catalog().load("NIFTY 50")["members"]
            members = {row["symbol"] for row in rows}
            if not 45 <= len(members) <= 55:
                return "nifty50_membership_unavailable"
        except (ValueError, RuntimeError, KeyError, TypeError, OSError):
            return "nifty50_membership_unavailable"
        if symbol not in members:
            return "outside_selected_nifty50_universe"
    if profiles.risk_enabled() and key != profiles.NETVOL:
        from services.trading_calendar import latest_completed_session

        try:
            if pd.Timestamp(evidence["signal_at"]).date() != latest_completed_session(
                now
            ):
                return "completed_signal_not_current"
        except (ValueError, TypeError, KeyError):
            return "completed_signal_not_current"
    if key == profiles.NETVOL:
        if evidence.get("execution_profile") != profiles.VERSION:
            return "weekly_positional_evidence_required"
        # Frozen server evidence stores the last observed trading day of the week.
        try:
            day = pd.Timestamp(evidence["observed_signal_session"]).date()
            if now.date() != next_session(day):
                return "weekly_signal_entry_session_expired"
        except (ValueError, KeyError, TypeError):
            return "weekly_signal_session_unavailable"
    return None
