"""Explicit one-shot release acceptance. Historical simulation only, never orders."""

import asyncio
import json
import logging
import os
import re
import sqlite3
from contextlib import closing

import httpx

from core.admin_contract import ADMIN_API_KEY_HEADER
from core.deployment_role import host_role
from core.research_proxy import destination
from core.storage_config import resolve_storage

LOG = logging.getLogger(__name__)
PREFIX = "research.connection.probe."


def claim(identifier):
    # Claim before POST; a crash or ambiguous acknowledgment cannot cause retry.
    path = resolve_storage().database.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(path, uri=True, timeout=3)) as db, db:
        return (
            db.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)",
                (PREFIX + identifier, json.dumps({"status": "claimed"})),
            ).rowcount
            == 1
        )


def probe_payload():
    raw = os.getenv("TRENDFORGE_RESEARCH_PROBE_STRATEGY_IDS", "").strip()
    if not raw:
        return dict(
            symbols=["SBIN"],
            strategy_id="tf_netvol_ema_rsi_pivot",
            horizon="short_term",
            stock_list="NIFTY 500",
            period="2y",
        )
    from backtest.expansion_risk_profile import RISK_SIZED
    from providers.nse_broad_market_constituents import (
        INDEX_CONFIGS,
        NSEBroadMarketConstituentProvider,
    )

    keys = list(dict.fromkeys(raw.split(",")))
    if not keys or not set(keys) <= RISK_SIZED:
        raise ValueError("Only the requested risk research strategies are supported")
    name = os.getenv("TRENDFORGE_RESEARCH_PROBE_STOCK_LIST", "NIFTY TOTAL MARKET")
    if name != "NIFTY TOTAL MARKET":
        raise ValueError("The risk comparison requires the full Total Market universe")
    membership = NSEBroadMarketConstituentProvider().load(name)
    symbols = list(dict.fromkeys(row["symbol"] for row in membership["members"]))
    config = INDEX_CONFIGS[name]
    if not config.minimum_count <= len(symbols) <= config.maximum_count:
        raise ValueError("Incomplete official universe")
    return dict(
        symbols=symbols,
        strategy_id=keys[0],
        strategy_ids=keys,
        horizon="short_term",
        stock_list=name,
        period="2y",
        risk_fraction=0.01,
        max_positions=5,
        move_stop_after_partial=True,
    )


def log_result(batch_id, strategy_id, report):
    from collections import Counter

    metrics = report.get("metrics") or {}
    parameters = report.get("parameters") or {}
    LOG.warning(
        "research_risk_comparison %s",
        json.dumps(
            dict(
                batch_id=batch_id,
                strategy_id=strategy_id,
                metrics={
                    key: metrics.get(key)
                    for key in (
                        "total_trades",
                        "net_profit",
                        "return_pct",
                        "max_drawdown_pct",
                        "profit_factor",
                        "transaction_costs",
                        "slippage_impact_estimate",
                        "max_observed_positions",
                    )
                },
                parameters={
                    key: parameters.get(key)
                    for key in (
                        "strategy_version",
                        "max_positions",
                        "risk_fraction",
                        "max_position_fraction",
                        "max_sl_dist_pct",
                        "min_sl_dist_pct",
                        "wide_stop_policy",
                        "partial_profit_r",
                        "move_stop_after_partial",
                        "post_partial_stop_entry_multiplier",
                    )
                },
                rejection_counts=report.get("rejection_counts", {}),
                exit_reason_counts=dict(
                    Counter(row.get("exit_reason") for row in report.get("rows", []))
                ),
                orders_submitted=0,
            ),
            sort_keys=True,
        ),
    )


async def log_comparison(client, origin, batch_id):
    response = await client.get(origin + f"/reports/batches/{batch_id}/workbench")
    response.raise_for_status()
    report = response.json().get("report") or {}
    if report.get("report_type") != "research_partition_manifest":
        log_result(batch_id, report.get("strategy_id"), report)
        return
    for row in report.get("rows", [])[:2]:
        child_id = row.get("batch_id", "")
        if not re.fullmatch(re.escape(batch_id) + r"-p[0-9]{3}", child_id):
            continue
        child = await client.get(origin + f"/reports/batches/{child_id}/workbench")
        child.raise_for_status()
        log_result(child_id, row.get("strategy_id"), child.json().get("report") or {})


async def run(identifier):
    try:
        origin, key = destination()
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=3),
            follow_redirects=False,
            trust_env=False,
            headers={ADMIN_API_KEY_HEADER: key},
        ) as client:
            ready = False
            for _ in range(120):
                try:
                    response = await client.get(origin + "/health")
                    ready = response.status_code == 200
                except httpx.HTTPError:
                    pass
                if ready:
                    break
                await asyncio.sleep(1)
            if not ready or not await asyncio.to_thread(claim, identifier):
                return
            from services.research_kite_session import sync_enabled, sync_session

            if sync_enabled():
                await sync_session(client, origin, key)
            payload = await asyncio.to_thread(probe_payload)
            response = await client.post(origin + "/reports/backtest", json=payload)
            if response.status_code != 202:
                LOG.warning(
                    "research_connection_probe status=submit_failed http=%s",
                    response.status_code,
                )
                return
            batch_id = response.json()["batch_id"]
            if not re.fullmatch(r"[\w.:-]{1,120}", batch_id):
                return
            LOG.warning(
                "research_connection_probe status=queued batch=%s orders_submitted=0",
                batch_id,
            )
            for attempt in range(1200):
                result = await client.get(
                    origin + f"/reports/batches/{batch_id}/workbench",
                    params={"metadata_only": "true"},
                )
                result.raise_for_status()
                status = result.json().get("status")
                if attempt % 30 == 0:
                    LOG.warning(
                        "research_connection_probe status=%s batch=%s", status, batch_id
                    )

                if status in {"failed", "cancelled"}:
                    LOG.warning(
                        "research_connection_probe status=%s batch=%s", status, batch_id
                    )
                    return
                if status == "completed":
                    if os.getenv("TRENDFORGE_RESEARCH_PROBE_STRATEGY_IDS", "").strip():
                        await log_comparison(client, origin, batch_id)
                    async with client.stream(
                        "GET", origin + f"/reports/batches/{batch_id}/report.csv"
                    ) as download:
                        download.raise_for_status()
                        size = 0
                        async for chunk in download.aiter_bytes():
                            size += len(chunk)
                    LOG.warning(
                        "research_connection_probe status=completed batch=%s "
                        "download_bytes=%s orders_submitted=0",
                        batch_id,
                        size,
                    )
                    return
                await asyncio.sleep(2)
            LOG.warning("research_connection_probe status=pending batch=%s", batch_id)
    except Exception as error:
        LOG.warning(
            "research_connection_probe status=unavailable error_type=%s "
            "orders_submitted=0",
            type(error).__name__,
        )


def start():
    identifier = os.getenv("TRENDFORGE_RESEARCH_PROBE_ID", "").strip()
    if host_role() != "paper" or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", identifier):
        return None
    return asyncio.create_task(run(identifier))
