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
            payload = dict(
                symbols=["SBIN"],
                strategy_id="tf_netvol_ema_rsi_pivot",
                horizon="short_term",
                stock_list="NIFTY 500",
                period="2y",
            )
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
            for _ in range(300):
                result = await client.get(
                    origin + f"/reports/batches/{batch_id}/workbench",
                    params={"metadata_only": "true"},
                )
                result.raise_for_status()
                status = result.json().get("status")
                if status in {"failed", "cancelled"}:
                    LOG.warning(
                        "research_connection_probe status=%s batch=%s", status, batch_id
                    )
                    return
                if status == "completed":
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
