"""One-use re-tests of the three saved independent-account portfolios."""

import asyncio
import json
import logging
import os
import re
from datetime import UTC, datetime

from core.deployment_role import host_role
from models.research_request import ResearchRequest
from scanner import positional_core as core
from services.positional_core_campaign import review
from services.research_batches import ResearchQueueFull

ENV = "TRENDFORGE_POSITIONAL_FINAL_RESEARCH"
LOG = logging.getLogger(__name__)
SOURCES = {
    "medium": (core.MEDIUM, "5y"),
    "long": (core.PRIMARY, "5y"),
    "vwma": (core.VWMA, "2y"),
}


def submit_one(manager, source, parameters, key, period):
    actual = (
        source["request"].get("period")
        or source["request"].get("settings", {}).get("period")
        or source["report"].get("period")
    )
    if source["strategy_id"] != key or actual != period:
        raise ValueError("Saved comparison source scope mismatch")
    payload = ResearchRequest.model_validate(
        dict(
            symbols=source["request"]["symbols"],
            strategy_id=key,
            horizon="short_term" if key == core.VWMA else "long_term",
            stock_list=source["stock_list"],
            period=period,
            initial_capital=parameters.get("initial_capital", 100000),
            risk_fraction=0.02,
            max_positions=parameters.get("max_positions", 3),
            cost_bps=parameters.get("cost_bps", 12),
            slippage_bps=parameters.get("slippage_bps", 5),
            **({"move_stop_after_partial": False} if key in core.FLAGSHIPS else {}),
        )
    ).model_dump(exclude_none=True)
    result = manager.submit("backtest", payload, matched_source_id=source["batch_id"])
    return {
        "batch_id": result["batch_id"],
        "source_batch": source["batch_id"],
        "strategy_id": key,
        "status": result["status"],
        "partition_count": len(result["request"].get("partitions") or [None]),
        "risk_fraction": 0.02,
        "move_stop_after_partial": False,
        "orders_submitted": 0,
    }


def start(app, *, kite_getter):
    raw = os.getenv(ENV, "")
    if not raw or host_role() != "research" or not core.finalized():
        return None
    try:
        intent = json.loads(raw)
        expiry = datetime.fromisoformat(intent["expires_at"])
        if (
            set(intent) != {"request_id", "expires_at", "source_batches"}
            or not re.fullmatch(r"[a-f0-9]{32}", intent["request_id"])
            or set(intent["source_batches"]) != set(SOURCES)
            or any(
                not re.fullmatch(r"batch-[a-f0-9]{32}", batch)
                for batch in intent["source_batches"].values()
            )
            or expiry.tzinfo is None
            or not 0 < (expiry - datetime.now(UTC)).total_seconds() <= 86400
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        LOG.warning("positional_final_research status=invalid_request")
        return None

    async def run():
        manager = app.state.research_manager_getter()
        db = manager.repository.db
        key = "positional.final.research:" + intent["request_id"]
        record = db.fetchone("SELECT value FROM settings WHERE key=?", (key,))
        if record and json.loads(record["value"])["status"] != "waiting_for_kite":
            LOG.warning("positional_final_research status=already_consumed")
            return
        results, summaries = [], []

        def save(status):
            db.execute(
                "INSERT INTO settings(key,value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (
                    key,
                    json.dumps(
                        {
                            "status": status,
                            "batches": results,
                            "source_reviews": summaries,
                        }
                    ),
                ),
            )

        try:
            reviewed = {}
            for name in SOURCES:
                reviewed[name] = await asyncio.to_thread(
                    review, manager, intent["source_batches"][name]
                )
                summaries.append(reviewed[name][2])
            LOG.warning(
                "positional_final_source_review %s",
                json.dumps(summaries, sort_keys=True),
            )
            save("waiting_for_kite")
            while datetime.now(UTC) < expiry:
                try:
                    profile = await asyncio.to_thread(lambda: kite_getter().profile())
                    if isinstance(profile, dict) and profile.get("user_id"):
                        break
                except Exception:
                    pass
                await asyncio.sleep(30)
            else:
                save("expired_without_kite")
                return
            claimed = db.execute(
                "UPDATE settings SET value=? WHERE key=? "
                "AND json_extract(value,'$.status')='waiting_for_kite'",
                (json.dumps({"status": "claimed"}), key),
            )
            if claimed.rowcount != 1:
                return
            for name, (strategy, period) in SOURCES.items():
                source, params, _ = reviewed[name]
                while datetime.now(UTC) < expiry:
                    try:
                        result = await asyncio.to_thread(
                            submit_one, manager, source, params, strategy, period
                        )
                        break
                    except ResearchQueueFull:
                        await asyncio.sleep(30)
                else:
                    save("expired_waiting_for_capacity")
                    return
                results.append(result)
                save("submitting")
                LOG.warning(
                    "positional_final_research_batch %s",
                    json.dumps(results[-1], sort_keys=True),
                )
            save("submitted")
            LOG.warning(
                "positional_final_research status=submitted batches=3 "
                "orders_submitted=0"
            )
        except Exception as error:
            save("failed")
            LOG.warning(
                "positional_final_research status=failed type=%s accepted=%s",
                type(error).__name__,
                len(results),
            )

    return asyncio.create_task(run(), name="positional-final-research")
