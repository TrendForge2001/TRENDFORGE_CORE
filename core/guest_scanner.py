"""A separate scanner account backed by the existing read-only research queue."""

import asyncio
import base64
import hmac
import os
import re
from functools import lru_cache
from html import escape
from time import monotonic
from urllib.parse import parse_qs

import httpx
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, RedirectResponse

from config.stock_lists import EQUITY_STOCK_LISTS
from core.admin_contract import ADMIN_API_KEY_HEADER
from core.owner_access import PRIVATE_HEADERS
from core.research_proxy import destination
from scanner.strategy_horizons import HORIZONS, horizon_strategies
from services.research_kite_session import sync_enabled, sync_session

PATH = "/guest/scanner"
JOB_ID = re.compile(r"batch-[0-9a-f]{32}")
ACTIVE = {"queued", "running"}
COLUMNS = ("symbol", "signal", "close", "entry", "stoploss", "target2", "data_reason")


def password():
    return os.getenv("TRENDFORGE_GUEST_SCANNER_PASSWORD", "").strip()


def page(title, body, status=200, headers=None):
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>{title}</title><style>
        body{{font:1rem system-ui;background:#101720;color:#eef3f8;margin:0}}
        main{{max-width:75rem;margin:2rem auto;padding:0 1rem}}
        form{{display:flex;gap:1rem;align-items:end;flex-wrap:wrap}}
        label{{display:grid;gap:.35rem}} button,select{{font:inherit;max-width:90vw;padding:.5rem}}
        a{{color:#65e4c5}} table{{border-collapse:collapse;width:100%}}
        th,td{{border-bottom:1px solid #354658;text-align:left;padding:.65rem}}
        .scroll{{overflow:auto}} code{{overflow-wrap:anywhere}}
        </style><main><h1>{title}</h1>{body}</main></html>""",
        status_code=status,
        headers={**PRIVATE_HEADERS, **(headers or {})},
    )


async def guest_credentials(_request):
    secret = password()
    if not secret:
        return page("Scanner account", "<p>Scanner access is unavailable.</p>", 503)
    return page(
        "Scanner account",
        f'<p>Username <code>scanner</code></p><p>Password <code>{escape(secret)}</code></p>'
        f'<p><a href="{PATH}">Open scanner sign-in</a></p>',
    )


def authenticated(request, secret):
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or len(value) > 512:
        return False
    try:
        user, _, supplied = base64.b64decode(value, validate=True).partition(b":")
    except ValueError:
        return False
    return user == b"scanner" and hmac.compare_digest(supplied, secret.encode())


@lru_cache(maxsize=1)
def constituent_catalog():
    from providers.nse_broad_market_constituents import NSEBroadMarketConstituentProvider
    from providers.stock_list_catalog import StockListCatalogProvider

    return StockListCatalogProvider(NSEBroadMarketConstituentProvider())


def stock_symbols(name):
    members = constituent_catalog().load(name)["members"]
    return list(dict.fromkeys(row["symbol"] for row in members))


def options():
    return {
        f"{horizon}:{choice['strategy_id']}": f"{name} · {HORIZONS[horizon]}"
        for horizon in HORIZONS
        for name, choice in horizon_strategies(horizon).items()
    }


def dropdown(name, label, choices):
    entries = "".join(
        f'<option value="{escape(key)}">{escape(value)}</option>'
        for key, value in choices.items()
    )
    return f'<label>{label}<select name="{name}">{entries}</select></label>'


class GuestScanner:
    """Keep the latest job for this scanner account and accept no external job IDs."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.job_id = None
        self.last_submit = -60.0
        self.completed = None

    async def __call__(self, request):
        secret = password()
        if not secret:
            return page("TrendForge Scanner", "<p>Scanner access is unavailable.</p>", 503)
        if not authenticated(request, secret):
            return page(
                "TrendForge Scanner", "<p>Sign in with your scanner account.</p>", 401,
                {"WWW-Authenticate": 'Basic realm="TrendForge Scanner", charset="UTF-8"'},
            )
        try:
            if request.method == "POST":
                return await self.submit(request)
            return await self.show()
        except (httpx.HTTPError, ValueError, OSError, KeyError, RuntimeError):
            return page(
                "TrendForge Scanner",
                f'<p>Research data is temporarily unavailable.</p><a href="{PATH}">Return to scanner</a>',
                503,
            )

    async def upstream(self, client, method, path, payload=None):
        remote = destination()
        if remote is None:
            raise ValueError("Research is unavailable")
        origin, key = remote
        if method == "POST" and sync_enabled():
            await sync_session(client, origin, key)
        response = await client.request(
            method, origin + path, headers={ADMIN_API_KEY_HEADER: key}, json=payload,
        )
        response.raise_for_status()
        return response.json()

    async def submit(self, request):
        if request.headers.get("origin") != f"https://{request.url.netloc}":
            return page("TrendForge Scanner", "<p>Invalid request origin.</p>", 403)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 2048:
                return page("TrendForge Scanner", "<p>Invalid scan request.</p>", 400)
            body.extend(chunk)
        fields = parse_qs(body.decode("utf-8"), max_num_fields=2)
        stock_list = fields.get("stock_list", [""])[0]
        strategy = fields.get("strategy", [""])[0]
        if stock_list not in EQUITY_STOCK_LISTS or strategy not in options():
            return page("TrendForge Scanner", "<p>Choose a stock list and strategy.</p>", 400)
        async with self.lock:
            if monotonic() - self.last_submit < 60:
                return RedirectResponse(PATH, status_code=303, headers=PRIVATE_HEADERS)
            async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
                if self.job_id and self.completed is None:
                    job = await self.upstream(client, "GET", f"/reports/batches/{self.job_id}/workbench?metadata_only=true")
                    if job["status"] in ACTIVE:
                        return RedirectResponse(PATH, status_code=303, headers=PRIVATE_HEADERS)
                symbols = await run_in_threadpool(stock_symbols, stock_list)
                horizon, strategy_id = strategy.split(":", 1)
                self.last_submit = monotonic()
                job = await self.upstream(client, "POST", "/reports/scan", {
                    "symbols": symbols, "stock_list": stock_list,
                    "horizon": horizon, "strategy_id": strategy_id,
                })
                if not JOB_ID.fullmatch(job["batch_id"]):
                    raise ValueError("Invalid research job")
                self.job_id, self.completed = job["batch_id"], None
        return RedirectResponse(PATH, status_code=303, headers=PRIVATE_HEADERS)

    async def show(self):
        form = '<form method="post" action="' + PATH + '">'
        form += dropdown("stock_list", "Stock list", {name: name for name in EQUITY_STOCK_LISTS})
        form += dropdown("strategy", "Strategy", options())
        form += '<button type="submit">Run scan</button></form>'
        if not self.job_id:
            return page("TrendForge Scanner", form)
        async with self.lock:
            if self.completed is None:
                async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
                    batch = await self.upstream(client, "GET", f"/reports/batches/{self.job_id}/workbench")
                    status = batch["status"]
                    if status != "completed":
                        return page(
                            "TrendForge Scanner", form + f"<p>Latest scan · {escape(status)}</p>"
                            f'<a href="{PATH}">Refresh status</a>',
                        )
                    report = batch["report"]
                    rows = report.get("rows", [])
                    if report.get("report_type") == "research_partition_manifest":
                        collected = []
                        for part in rows:
                            child = part["batch_id"]
                            if not re.fullmatch(re.escape(self.job_id) + r"-p[0-9]{3,5}", child):
                                raise ValueError("Invalid scan partition")
                            result = await self.upstream(client, "GET", f"/reports/batches/{child}/workbench")
                            collected.extend(result["report"]["rows"])
                        rows = collected
                    self.completed = [
                        tuple(row.get(key) for key in COLUMNS) for row in rows
                    ]
            results = self.completed
        headings = ("Stock", "Signal", "Close", "Entry", "Stop", "Target", "Data reason")
        header = "".join(f"<th scope='col'>{key}</th>" for key in headings)
        table = "".join(
            "<tr>" + "".join(
                f"<td>{escape('—' if value is None else str(value))}</td>"
                for value in row
            ) + "</tr>" for row in results
        )
        return page("TrendForge Scanner", form + f"""
            <p>{len(results)} stock evaluations</p>
            <div class="scroll"><table><thead><tr>{header}</tr></thead>
            <tbody>{table}</tbody></table></div>
        """)
