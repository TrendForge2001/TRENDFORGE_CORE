"""Owner's shared-account policy and transparent score-based allocation."""

from __future__ import annotations

import math

ACCOUNT_CAPITAL = 100_000.0
DEPLOYMENT_LIMIT = ACCOUNT_CAPITAL
CASH_RESERVE = 0.0
MAX_POSITIONS = 3


def number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def risk_details(entry, stoploss, target, *, side="BUY") -> dict:
    entry, stoploss, target = map(number, (entry, stoploss, target))
    side = side if isinstance(side, str) else ""
    short = side in {"SELL", "SHORT"}
    if (
        entry is None
        or stoploss is None
        or target is None
        or side not in {"BUY", "LONG", "SELL", "SHORT"}
        or not (
            0 < target < entry < stoploss if short else 0 < stoploss < entry < target
        )
    ):
        return {"reward_risk": None, "risk_reward": "Unavailable"}
    risk, reward = (
        (stoploss - entry, entry - target)
        if short
        else (entry - stoploss, target - entry)
    )
    return {
        "risk_per_share": risk,
        "reward_per_share": reward,
        "reward_risk": reward / risk,
        "risk_reward": f"1:{reward / risk:.2f}",
    }


def allocate_candidates(rows: list[dict], *, budget: float, slots: int) -> list[dict]:
    """Directional entry candidates with valid brackets; no profit prediction."""
    if number(budget) is None or budget < 0 or not 0 <= slots <= MAX_POSITIONS:
        raise ValueError("Invalid portfolio allocation budget")
    eligible = {}
    for row in rows:
        score = number(row.get("score"))
        side = row.get("signal")
        risk = risk_details(
            row.get("entry"), row.get("stoploss"), row.get("target2"), side=side
        )
        if (
            side not in {"BUY", "SELL"}
            or score is None
            or not 0 < score <= 100
            or risk["reward_risk"] is None
            or not row.get("symbol")
        ):
            continue
        item = {
            **row,
            **risk,
            "score": score,
            "entry": number(row.get("entry")),
            "stoploss": number(row.get("stoploss")),
            "target2": number(row.get("target2")),
        }
        old = eligible.get(row["symbol"])
        if old is None or score > old["score"]:
            eligible[row["symbol"]] = item
    ranked = sorted(
        eligible.values(),
        key=lambda row: (-row["score"], -row["reward_risk"], row["symbol"]),
    )[:slots]
    total = math.fsum(row["score"] for row in ranked)
    return [
        {
            **row,
            "weight_pct": row["score"] / total * 100,
            "allocation_budget": budget * row["score"] / total,
        }
        for row in ranked
    ]


def evidence_rows(rows: list[dict], *, preserve_hold=False) -> list[dict]:
    """Flatten actual source indicator values for tables and safe exports."""
    result = []
    for row in rows:
        risk = risk_details(
            row.get("entry"),
            row.get("stoploss"),
            row.get("target2"),
            side=row.get("side") or ("SELL" if row.get("signal") == "SELL" else "BUY"),
        )
        indicators = row.get("indicators")
        plan = row.get("entry_plan") or {}
        position_exit = row.get("signal") == "EXIT" or (
            row.get("signal") == "SELL" and row.get("side") == "LONG"
        )
        if row.get("research_setup"):
            risk = {
                key: plan.get(key)
                for key in ("risk_reward", "risk_per_share", "reward_risk")
            }
        result.append(
            {
                **{
                    key: row.get(key)
                    for key in (
                        "symbol",
                        "side",
                        "signal",
                        "score",
                        "entry",
                        "stoploss",
                        "target2",
                        "close",
                        "interval",
                        "bar_at",
                        "execution_eligible",
                        "execution_blocked_reason",
                        "data_status",
                        "data_source",
                        "exit_policy_version",
                        "data_code",
                        "data_reason",
                        "retryable",
                        "observed_daily_bars",
                        "completed_weekly_bars",
                        "consecutive_completed_weeks",
                        "required_completed_weeks",
                    )
                },
                "signal": "WAIT"
                if row.get("signal") == "HOLD" and not preserve_hold
                else row.get("signal"),
                **{
                    key: row[key]
                    for key in (
                        "signal_semantics",
                        "exit_signal_close",
                        "exit_trigger_level",
                        "exit_trigger_rule",
                        "exit_order_type",
                    )
                    if row.get(key) is not None
                },
                **{
                    key: value
                    for key in (
                        "entry_order_type",
                        "entry_trigger",
                        "stop_is_resting_order",
                        "partial_target",
                        "second_target",
                        "target_condition",
                    )
                    if not position_exit
                    and (value := plan.get(key, row.get(key))) is not None
                },
                **(
                    {
                        key: row.get(key)
                        for key in ("error", "error_code", "error_reference")
                    }
                    if row.get("signal") == "ERROR"
                    else {}
                ),
                **risk,
                **{
                    f"gate_{key}": value
                    for key, value in (row.get("technical_evidence") or {}).items()
                    if row.get("research_setup") and isinstance(value, bool)
                },
                **(
                    {
                        "stock_rating": (row.get("institutional_rating") or {}).get(
                            "rating"
                        ),
                        "rating_score": (row.get("institutional_rating") or {}).get(
                            "score"
                        ),
                        "institutional_score": (
                            row.get("institutional_rating") or {}
                        ).get("institutional_score"),
                        "rating_technical_score": (
                            row.get("institutional_rating") or {}
                        ).get("technical_score"),
                        "rating_reason": (row.get("institutional_rating") or {}).get(
                            "reason"
                        ),
                        "rating_horizon": (row.get("institutional_rating") or {}).get(
                            "horizon"
                        ),
                        **{
                            name: (row.get("institutional_rating") or {}).get(source)
                            for name, source in (
                                ("institutional_activity", "activity_signal"),
                                ("rating_technical_state", "technical_state"),
                                ("rating_data_coverage", "data_coverage"),
                                ("rating_disclosure_time", "disclosure_time"),
                                ("rating_activity_window_end", "activity_window_end"),
                                ("rating_bar_closed_at", "bar_closed_at"),
                            )
                        },
                    }
                    if "institutional_rating" in row
                    else {}
                ),
                **(
                    {
                        "entry_state": row.get("entry_state"),
                        "pivot_period": plan.get("pivot_period"),
                        "pivot_room_r": plan.get("pivot_room_r"),
                        "nearest_pivot": plan.get("nearest_directional_pivot"),
                        "entry_validity": "Next candle only",
                        "pivot_room_note": plan.get("pivot_room_note"),
                    }
                    if row.get("research_setup")
                    else {}
                ),
                **{
                    f"indicator_{key}": number(value)
                    for key, value in (
                        indicators.items() if isinstance(indicators, dict) else []
                    )
                },
            }
        )
    return result
