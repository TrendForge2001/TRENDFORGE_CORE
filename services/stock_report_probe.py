"""Owner-requested one-shot stock-report acceptance; reads only, never orders."""

import asyncio
import json
import logging
import os
import re

from core.deployment_role import host_role

LOG = logging.getLogger(__name__)


async def run(service, identifier, symbol, *, claim=None):
    if claim is None:
        from services.research_connection_probe import claim
    try:
        if not await asyncio.to_thread(claim, "stock-report-" + identifier):
            return
        for horizon in ("short_term", "long_term"):
            report = await asyncio.to_thread(
                service.build, symbol, horizon=horizon, force_refresh=True
            )
            error = report.get("market_error") or {}
            price = report.get("price", {}).get("value")
            LOG.warning(
                "stock_report_probe %s",
                json.dumps(
                    {
                        "symbol": symbol,
                        "horizon": horizon,
                        "status": "available"
                        if price is not None and not error
                        else "needs_attention",
                        "price_available": price is not None,
                        "candles": len(report.get("candles") or []),
                        "data_code": error.get("data_code"),
                        "data_status": report.get("technical", {}).get("data_status"),
                        "company_status": report.get("company", {}).get("status"),
                        "company_metric_count": len(
                            report.get("company", {}).get("metrics") or {}
                        ),
                        "orders_submitted": 0,
                    },
                    sort_keys=True,
                ),
            )
    except Exception as error:
        LOG.warning(
            "stock_report_probe %s",
            json.dumps(
                {
                    "status": "unavailable",
                    "error_type": type(error).__name__,
                    "orders_submitted": 0,
                },
                sort_keys=True,
            ),
        )


def start(app):
    identifier = os.getenv("TRENDFORGE_STOCK_REPORT_PROBE_ID", "")
    symbol = os.getenv("TRENDFORGE_STOCK_REPORT_PROBE_SYMBOL", "UBL")
    service = getattr(app.state, "stock_report_service", None)
    if (
        host_role() != "paper"
        or service is None
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", identifier)
        or not re.fullmatch(r"[A-Z0-9][A-Z0-9&._-]{0,29}", symbol)
    ):
        return None

    async def after_startup():
        # Avoid competing with the release backtest and broker readiness probes.
        await asyncio.sleep(30)
        for candidate in dict.fromkeys((symbol, "RELIANCE")):
            await run(service, identifier + "-" + candidate, candidate)

    return asyncio.create_task(after_startup(), name="stock-report-acceptance")
