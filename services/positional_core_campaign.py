"""One-use saved-report review and matched independent-account research only."""

import asyncio
import json
import logging
import os
import re
from collections import defaultdict
from datetime import UTC, datetime

from core.deployment_role import host_role
from models.research_request import ResearchRequest
from scanner import positional_core as core

LOG = logging.getLogger(__name__)
ENV = "TRENDFORGE_POSITIONAL_CORE_RESEARCH"


def review(manager, batch_id):
    parent = manager.repository.get(batch_id)
    if not parent or parent["status"] != "completed" or parent["kind"] != "backtest":
        raise ValueError("Completed saved source report unavailable")
    report = parent.get("report") or {}
    child_ids = (
        [row["batch_id"] for row in report.get("rows", [])]
        if report.get("report_type") == "research_partition_manifest"
        else [batch_id]
    )
    if not 1 <= len(child_ids) <= 64:
        raise ValueError("Source account count is invalid")
    groups = defaultdict(float)
    net = fees = slippage = 0.0
    green = count = 0
    first_parameters = None
    included = set()
    actual_starts, actual_ends = [], []
    for child_id in child_ids:
        if child_id != batch_id and not re.fullmatch(
            re.escape(batch_id) + r"-p[0-9]{3}", child_id
        ):
            raise ValueError("Source account lineage mismatch")
        child = manager.repository.get(child_id)
        if (
            not child
            or child["status"] != "completed"
            or child["strategy_id"] != parent["strategy_id"]
        ):
            raise ValueError("Source account is incomplete or has a different strategy")
        saved = child.get("report") or {}
        metrics = saved.get("metrics") or {}
        parameters = saved.get("parameters") or {}
        if first_parameters is not None and any(
            first_parameters.get(key) != parameters.get(key)
            for key in (
                "initial_capital",
                "risk_fraction",
                "max_positions",
                "cost_bps",
                "slippage_bps",
                "move_stop_after_partial",
            )
        ):
            raise ValueError("Source account policies differ")
        first_parameters = first_parameters or parameters
        value = float(metrics["net_profit"])
        net += value
        green += value > 0
        count += int(metrics["total_trades"])
        fees += float(metrics.get("transaction_costs", 0))
        slippage += float(metrics.get("slippage_impact_estimate", 0))
        alignment = saved.get("history_alignment") or {}
        included.update(alignment.get("included_symbols") or [])
        if alignment.get("start_date"):
            actual_starts.append(alignment["start_date"])
        if alignment.get("end_date"):
            actual_ends.append(alignment["end_date"])
        for row in saved.get("rows", []):
            groups[(child_id, row["symbol"], row["entry_at"])] += float(row["net_pnl"])
    if len(groups) != count or abs(sum(groups.values()) - net) > 0.02 * len(child_ids):
        raise ValueError("Source fill and closed-trade totals do not reconcile")
    wins = [value for value in groups.values() if value > 0]
    losses = [value for value in groups.values() if value < 0]
    summary = {
        "source_batch": batch_id,
        "effective_period": (
            parent["request"].get("period")
            or parent["request"].get("settings", {}).get("period")
            or report.get("period")
        ),
        "strategy_id": parent["strategy_id"],
        "account_scope": "independent_accounts"
        if len(child_ids) > 1
        else "one_shared_account",
        "account_count": len(child_ids),
        "profitable_accounts": green,
        "initial_capital_total": len(child_ids)
        * float(first_parameters.get("initial_capital", 100000)),
        "included_symbols": len(included),
        "closed_trades": count,
        "net_profit_sum_independent_accounts": round(net, 2),
        "win_rate": len(wins) / count * 100 if count else None,
        "profit_factor": sum(wins) / abs(sum(losses)) if losses else None,
        "fees": round(fees, 2),
        "slippage": round(slippage, 2),
        "earliest_actual_start": min(actual_starts) if actual_starts else None,
        "latest_actual_end": max(actual_ends) if actual_ends else None,
        "parameters": {
            key: first_parameters.get(key)
            for key in (
                "risk_fraction",
                "max_positions",
                "allocation_per_trade",
                "signal_interval",
                "move_stop_after_partial",
                "pivot_period",
                "cost_bps",
                "slippage_bps",
            )
        },
        "shared_account_return_verified": False,
    }
    return parent, first_parameters, summary


def submit_comparisons(manager, source, parameters):
    request = source["request"]
    if (
        source["strategy_id"] != core.PRIMARY
        or (
            request.get("period")
            or request.get("settings", {}).get("period")
            or source.get("report", {}).get("period")
        )
        != "5y"
        or float(parameters.get("risk_fraction", 0)) != 0.02
    ):
        raise ValueError("The source must be the five-year 2% EMA100/200 run")
    common = dict(
        symbols=request["symbols"],
        horizon="long_term",
        stock_list=source["stock_list"],
        period="5y",
        initial_capital=float(parameters.get("initial_capital", 100000)),
        risk_fraction=0.02,
        max_positions=int(parameters.get("max_positions", 3)),
        cost_bps=float(parameters.get("cost_bps", 12)),
        slippage_bps=float(parameters.get("slippage_bps", 5)),
    )
    results = []
    for key, lock in ((core.MEDIUM, False), (core.PRIMARY, True)):
        payload = ResearchRequest.model_validate(
            {**common, "strategy_id": key, "move_stop_after_partial": lock}
        ).model_dump(exclude_none=True)
        batch = manager.submit(
            "backtest", payload, matched_source_id=source["batch_id"]
        )
        results.append(
            {
                "batch_id": batch["batch_id"],
                "strategy_id": key,
                "move_stop_after_partial": lock,
                "partition_count": len(batch["request"].get("partitions") or [None]),
                "status": batch["status"],
                "risk_fraction": 0.02,
                "source_batch": source["batch_id"],
                "orders_submitted": 0,
            }
        )
    return results


def start(app, *, kite_getter):
    raw = os.getenv(ENV, "")
    if not raw or host_role() != "research" or not core.enabled():
        return None
    try:
        intent = json.loads(raw)
        if set(intent) != {"request_id", "long_batch", "netvol_batch", "expires_at"}:
            raise ValueError
        if not re.fullmatch(r"[a-f0-9]{32}", intent["request_id"]):
            raise ValueError
        if any(
            not re.fullmatch(r"batch-[a-f0-9]{32}", intent[key])
            for key in ("long_batch", "netvol_batch")
        ):
            raise ValueError
        expiry = datetime.fromisoformat(intent["expires_at"])
        if (
            expiry.tzinfo is None
            or not 0 < (expiry - datetime.now(UTC)).total_seconds() <= 86400
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        LOG.warning("positional_core_research status=invalid_or_expired_request")
        return None

    async def run():
        manager = app.state.research_manager_getter()
        db = manager.repository.db
        key = "positional.core.research:" + intent["request_id"]
        record = db.fetchone("SELECT value FROM settings WHERE key=?", (key,))
        if record and json.loads(record["value"]).get("status") not in {
            "waiting_for_kite"
        }:
            LOG.warning("positional_core_research status=already_consumed")
            return

        def save(value):
            db.execute(
                "INSERT INTO settings(key,value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)),
            )

        try:
            source, params, summary = await asyncio.to_thread(
                review, manager, intent["long_batch"]
            )
            _, _, rejected = await asyncio.to_thread(
                review, manager, intent["netvol_batch"]
            )
            LOG.warning(
                "positional_core_source_review %s",
                json.dumps([summary, rejected], sort_keys=True),
            )
            save({"status": "waiting_for_kite", "source_review": summary})
            announced = False
            while datetime.now(UTC) < expiry:
                try:
                    profile = await asyncio.to_thread(lambda: kite_getter().profile())
                    authenticated = isinstance(profile, dict) and bool(
                        profile.get("user_id")
                    )
                except Exception:
                    authenticated = False
                if authenticated:
                    break
                if not announced:
                    LOG.warning(
                        "positional_core_research status=waiting_for_kite "
                        "orders_submitted=0"
                    )
                    announced = True
                await asyncio.sleep(30)
            else:
                save({"status": "expired_without_kite"})
                return
            # Claim before submitting; never replay an ambiguous submission.
            claimed = db.execute(
                "UPDATE settings SET value=? WHERE key=? "
                "AND json_extract(value,'$.status')='waiting_for_kite'",
                (json.dumps({"status": "claimed", "source_review": summary}), key),
            )
            if claimed.rowcount != 1:
                return
            results = await asyncio.to_thread(
                submit_comparisons, manager, source, params
            )
            save({"status": "submitted", "batches": results, "source_review": summary})
            LOG.warning(
                "positional_core_research %s",
                json.dumps({"status": "submitted", "batches": results}, sort_keys=True),
            )
        except Exception as error:
            period_message = "The source must be the five-year 2% EMA100/200 run"
            membership_message = (
                "Matched accounts must retain the source stock order and membership"
            )
            known = {
                period_message: "source_period_or_risk",
                "A completed matching source portfolio is required": "source_scope",
                membership_message: "source_membership",
            }
            code = known.get(str(error), "request_validation")
            save(
                {"status": "failed", "failure_type": type(error).__name__, "code": code}
            )
            LOG.warning(
                "positional_core_research status=failed type=%s code=%s",
                type(error).__name__,
                code,
            )

    return asyncio.create_task(run(), name="positional-core-research")
