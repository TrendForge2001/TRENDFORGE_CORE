"""Describe recorded entry gates without changing strategy or admission rules."""

from collections import defaultdict

GATES = {
    "tf_netvol_ema_rsi_pivot": (
        "native_indicator_warmup",
        "ema_trend_and_extension",
        "rsi_momentum",
        "buying_volume",
        "pivot_reclaim",
        "headroom_to_first_target",
    ),
    "tf_adx_trend_pullback": (
        "native_indicator_warmup",
        "ema_uptrend",
        "adx_at_least_25",
        "pullback_to_ema20",
        "rising_rsi_45_to_65",
        "valid_stop_and_target",
    ),
    "tf_macd_momentum_turn": (
        "native_indicator_warmup",
        "bullish_macd_cross",
        "volume_at_least_1_1x",
        "valid_stop_and_target",
    ),
    "tf_donchian_breakout": (
        "native_indicator_warmup",
        "close_breaks_prior_20_high",
        "adx_at_least_20",
        "rsi_at_least_55",
        "valid_stop_and_target",
    ),
    "tf_pivot_reversal": (
        "native_indicator_warmup",
        "bullish_reversal_candle",
        "monthly_s1_reclaim",
        "rising_rsi_below_45",
        "valid_stop_and_target",
    ),
}
GATES["tf_netvol_long_term"] = GATES["tf_netvol_ema_rsi_pivot"]


def entry_gate_summary(rows, strategy_id):
    """Independent gate counts plus survivors in a fixed diagnostic order.

    A missing Boolean is unknown, never a false failure or an implied pass.
    Data/entry eligibility is reported separately from technical qualification.
    """
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("strategy_id") or strategy_id or "unrecorded"].append(row)
    summaries = []
    for key, cohort in groups.items():
        observed = {
            name[5:]
            for row in cohort
            for name, value in row.items()
            if name.startswith("gate_") and type(value) is bool
        }
        if not observed and key not in GATES:
            continue
        order = list(GATES.get(key, ()))
        order += sorted(observed - set(order))
        survivors = set(range(len(cohort)))
        stages = []
        for gate in order:
            values = [row.get("gate_" + gate) for row in cohort]
            passed = sum(value is True for value in values)
            failed = sum(value is False for value in values)
            entered = survivors.copy()
            survivors = {i for i in entered if values[i] is True}
            stages.append(
                {
                    "gate": gate,
                    "checked": passed + failed,
                    "passed": passed,
                    "failed": failed,
                    "not_evaluated": len(cohort) - passed - failed,
                    "first_failure": sum(values[i] is False for i in entered),
                    "remaining_after_gate": len(survivors),
                }
            )
        summaries.append(
            {
                "strategy_id": key,
                "evaluated": len(cohort),
                "all_conditions_passed": len(survivors),
                "entry_eligible": sum(
                    row.get("execution_eligible") is True for row in cohort
                ),
                "warming_up": sum(
                    row.get("data_status") == "WARMING_UP" for row in cohort
                ),
                "unavailable": sum(
                    row.get("signal") == "ERROR"
                    or row.get("data_status") == "UNAVAILABLE"
                    for row in cohort
                ),
                "stale": sum(row.get("data_status") == "STALE" for row in cohort),
                "gates": stages,
            }
        )
    return summaries


def gate_table(summaries):
    rows = [
        {"strategy_id": summary["strategy_id"], **stage}
        for summary in summaries
        for stage in summary["gates"]
    ]
    columns = list(rows[0]) if rows else ["strategy_id", "gate"]
    return columns, [[row.get(key) for key in columns] for row in rows]
