"""Serve the compiled workbench and its owner-only Core routes in the unified app."""

from __future__ import annotations

import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config.stock_lists import EQUITY_STOCK_LISTS
from core.admin_contract import (
    ADMIN_API_KEY_ENV,
    ADMIN_API_KEY_HEADER,
    MIN_ADMIN_API_KEY_LENGTH,
)
from core.report_access import kite_unlocked
from core.workbench_assets import WORKBENCH_BUNDLE_PATH, workbench_entries

ROOT = "/app/workbench"
API_ROOT = ROOT + "/api/core"
BUNDLE = Path(__file__).resolve().parents[1] / WORKBENCH_BUNDLE_PATH
READ = re.compile(
    r"/(?:reports/batches(?:/[\w.:-]+/(?:workbench|consolidated\.xlsx|report\.(?:csv|xlsx)))?"
    r"|reports/stocks/[A-Z0-9][A-Z0-9._&-]{0,29}(?:/report\.html)?"
    r"|reports/backtest-queue(?:/queued-stocks\.xlsx|/[\w.:-]+/trades\.xlsx)?"
    r"|workbench/(?:catalog|session|connection|benchmark|ema-pivot-basket(?:/saved|/jobs|/preview/[A-Z0-9._&-]+)?|candles/[A-Z0-9._&-]+)"
    r"|institutional/big-shark/selector"
    r"|paper/(?:readiness|automation|trade-reports(?:\.xlsx)?)"
    r"|technical/multi-strategy/validation/status"
    r"|institutional/big-shark(?:/sources|/trades/template|/workbook)?"
    r"|workspace/kite-(?:session|network-readiness|trading-readiness)"
    r"|(?:production/)?health)"
)
WATCHLIST_READS = frozenset(
    f"/workspace/watchlist/{name}/constituents" for name in EQUITY_STOCK_LISTS
)
WRITE = frozenset(
    {
        "/reports/scan",
        "/workbench/ema-pivot-basket",
        "/workbench/ema-pivot-basket/jobs",
        "/workbench/ema-pivot-basket/jobs/control",
        "/reports/backtest",
        "/reports/backtest-queue/start",
        "/paper/open",
        "/paper/positions/close",
        "/technical/multi-strategy/validation/run",
        "/workspace/kite/order-preview",
        "/workspace/kite/manual/unlock",
        "/workspace/kite/manual/review",
        "/workspace/kite/manual/submit",
        "/institutional/big-shark/sources/refresh",
        "/institutional/big-shark/confirm",
        "/paper/kill-switch",
        "/paper/monitor/tick",
        "/paper/strategy-monitor/tick",
    }
)
UPLOADS = {"/institutional/big-shark/import", "/institutional/big-shark/trades/import"}
KITE_UNLOCK = "/workspace/kite/manual/unlock"
STREAK_SCAN = re.compile(r"/workbench/streak-scan/tf_scan_[a-z0-9_]+")
VOLUME_SCAN_STATUS = {
    "/workbench/streak-scan/tf_scan_volume_breakout_2x",
    "/workbench/streak-scan/tf_scan_volume_breakout_3x",
}
SCAN_RECHECK = re.compile(r"/reports/batches/[\w.:-]+/(?:retry-errors|cancel)")
ADMIN_HEADER = ADMIN_API_KEY_HEADER.lower().encode("ascii")


class OwnerWorkbenchAPI:
    """Dispatch the research allowlist inside Core using its server credential.

    The unified application's owner middleware authenticates this entire mount.
    The browser never receives an administrative credential.
    """

    def __init__(self, core_app):
        self.core_app = core_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        path = scope["path"].removeprefix(scope["root_path"])
        method = scope["method"]
        headers = Headers(scope=scope)
        media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
        if ".." in path or not (
            (
                method == "PUT"
                and path
                in {"/paper/automation", "/institutional/big-shark/sources/config"}
            )
            or (
                method == "GET"
                and (
                    path in WATCHLIST_READS
                    or READ.fullmatch(path)
                    or path in VOLUME_SCAN_STATUS
                )
            )
            or (
                method == "POST"
                and (
                    path in WRITE
                    or path in UPLOADS
                    or SCAN_RECHECK.fullmatch(path)
                    or STREAK_SCAN.fullmatch(path)
                )
            )
        ):
            response = JSONResponse({"detail": "Route unavailable"}, status_code=404)
        elif method in {"POST", "PUT"} and (
            headers.get("x-trendforge-workbench") != "1"
            or media_type
            != ("multipart/form-data" if path in UPLOADS else "application/json")
        ):
            response = JSONResponse(
                {"detail": "Invalid workbench request"}, status_code=403
            )
        elif (
            path.startswith("/workspace/kite")
            and path != KITE_UNLOCK
            and not kite_unlocked(headers.get("x-trendforge-kite-unlock"))
        ):
            response = JSONResponse(
                {"detail": "Unlock the Kite window again"}, status_code=401
            )
        else:
            from core.research_proxy import forward_research

            if await forward_research(scope, path, receive, send):
                return
            key = os.getenv(ADMIN_API_KEY_ENV, "").strip()
            if len(key) >= MIN_ADMIN_API_KEY_LENGTH:
                headers = [
                    (name, value)
                    for name, value in scope["headers"]
                    if name not in {ADMIN_HEADER, b"x-trendforge-kite-unlock"}
                ]
                headers.append((ADMIN_HEADER, key.encode("utf-8")))
                upstream = {
                    **scope,
                    "path": path,
                    "raw_path": path.encode("utf-8"),
                    "root_path": "",
                    "app_root_path": "",
                    "headers": headers,
                }
                if path in {"/production/health", "/health"} and not scope.get(
                    "query_string"
                ):
                    upstream["query_string"] = b"details=true"
                await self.core_app(upstream, receive, send)
                return
            response = JSONResponse(
                {"detail": "The Core admin key is unavailable on the server"},
                status_code=503,
            )
        await response(scope, receive, send)


def workbench_routes(core_app, streamlit_app, bundle=None):
    """Return private routes and their static bundle lifetime when installed."""
    archive = BUNDLE if bundle is None else bundle
    if not archive.is_file():
        return [], None
    extracted = TemporaryDirectory(prefix="trendforge-workbench-")
    try:
        with ZipFile(archive) as contents:
            entries = workbench_entries(contents, archive.stat().st_size)
            contents.extractall(extracted.name, members=entries)
        directory = Path(extracted.name)
        for view in ("scanner", "stocks", "backtests", "strategies", "runs", "health"):
            if not (directory / view / "index.html").is_file():
                raise RuntimeError(f"Incomplete TrendForge workbench bundle: {view}")
        static = StaticFiles(directory=directory, html=True)
    except Exception:
        extracted.cleanup()
        raise

    async def scanner(_request):
        return RedirectResponse(ROOT + "/command-centre/", status_code=307)

    async def classic(request):
        path = (
            request.path_params.get("page")
            or request.url.path.rstrip("/").split("/")[-1]
        )
        path = path.strip("/").replace("-", "_")
        destination = {
            "live_kite": "kite",
            "paper_session": "paper",
            "paper_trading": "paper",
            "paper_portfolio": "paper",
            "fundamental_scan": "fundamentals",
            "institutional_scanner": "institutional",
            "kite_backtesting": "backtests",
            "reports": "runs",
            "stock_reports": "stocks",
        }.get(path, "scanner")
        query = request.url.query
        return RedirectResponse(
            f"{ROOT}/{destination}/" + ("?" + query if query else ""), status_code=307
        )

    return [
        Route("/app/", scanner, methods=["GET", "HEAD"]),
        Route(ROOT + "/", scanner, methods=["GET", "HEAD"]),
        Mount(API_ROOT, app=OwnerWorkbenchAPI(core_app), name="workbench-api"),
        Mount(ROOT, app=static, name="workbench-ui"),
        Route("/app/classic", classic, methods=["GET", "HEAD"]),
        Route("/app/classic/{page:path}", classic, methods=["GET", "HEAD"]),
        Route("/app/{page:path}", classic, methods=["GET", "HEAD"]),
    ], extracted
