"""Owner workbench research routing; secrets stay on the server."""

import os
import re
from urllib.parse import parse_qs, urlsplit

import httpx
from starlette.responses import JSONResponse, StreamingResponse

from core.admin_contract import ADMIN_API_KEY_HEADER, MIN_ADMIN_API_KEY_LENGTH
from core.deployment_role import host_role

JOBS = re.compile(
    r"/reports/(?:scan|backtest|backtest-queue(?:/start|/queued-stocks\.xlsx|/[\w.:-]+/trades\.xlsx)?|batches(?:/[\w.:-]+(?:/(?:workbench|cancel|retry-errors|consolidated\.xlsx|report\.(?:csv|xlsx)))?)?)"
)
MAX_REQUEST_BYTES = 65536


class RoutingConfigurationError(ValueError):
    pass


def destination():
    """Accept TLS origins or an explicitly configured private service address."""
    url = os.getenv("TRENDFORGE_RESEARCH_API_URL", "").strip()
    internal = os.getenv("TRENDFORGE_RESEARCH_API_HOSTPORT", "").strip()
    if not url and not internal:
        return None
    if url and internal:
        raise RoutingConfigurationError("Configure one research destination")
    if internal:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,120}:[0-9]{2,5}", internal):
            raise RoutingConfigurationError("Invalid private research address")
        url = "http://" + internal
    parsed = urlsplit(url)
    if (
        not parsed.hostname
        or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or (not internal and parsed.scheme != "https")
    ):
        raise RoutingConfigurationError("Invalid research origin")
    key = os.getenv("TRENDFORGE_RESEARCH_API_KEY", "").strip()
    if len(key) < MIN_ADMIN_API_KEY_LENGTH or not key.isascii():
        raise RoutingConfigurationError("Research credential is unavailable")
    return url.rstrip("/"), key


async def forward_research(scope, path, receive, send):
    """Return false only when the existing local route should handle the read."""
    is_research_path = JOBS.fullmatch(path) or re.fullmatch(
        r"/workbench/streak-scan/tf_scan_[a-z0-9_]+",
        path,
    )
    if host_role() != "paper" or not is_research_path:
        return False
    volume_scan = path in {
        "/workbench/streak-scan/tf_scan_volume_breakout_2x",
        "/workbench/streak-scan/tf_scan_volume_breakout_3x",
    }
    query = scope.get("query_string", b"")
    if scope["method"] == "GET" and parse_qs(query.decode()).get("archive") == [
        "local"
    ]:
        return False
    try:
        remote = destination()
    except (RoutingConfigurationError, ValueError):
        response = JSONResponse(
            {
                "detail": "The research connection is not configured correctly. "
                "Contact the workspace owner."
            },
            status_code=503,
        )
        await response(scope, receive, send)
        return True
    if remote is None:
        if scope["method"] == "GET":
            return False
        response = JSONResponse(
            {
                "detail": "Backtests need a separate research service. "
                "No research service is connected to this paper workspace yet."
            },
            status_code=503,
        )
        await response(scope, receive, send)
        return True
    origin, key = remote
    started = False

    async def tracked_send(message):
        nonlocal started
        if message["type"] == "http.response.start":
            started = True
        await send(message)

    body = bytearray()
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return True
        body.extend(message.get("body", b""))
        if len(body) > MAX_REQUEST_BYTES:
            await JSONResponse(
                {"detail": "Research request is too large"}, status_code=413
            )(scope, receive, send)
            return True
        if not message.get("more_body"):
            break
    # No browser cookies, local admin key, Origin, or Authorization are forwarded.
    headers = {ADMIN_API_KEY_HEADER: key, "Content-Type": "application/json"}
    try:
        from services.research_kite_session import (
            ResearchSessionUnavailable,
            sync_enabled,
            sync_session,
        )

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=5),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            needs_session = scope["method"] == "POST" and not path.endswith("/cancel")
            needs_session |= path.startswith("/workbench/streak-scan/")
            if needs_session and sync_enabled():
                await sync_session(client, origin, key)
            async with client.stream(
                scope["method"],
                origin + path,
                params=query.decode(),
                content=bytes(body),
                headers=headers,
                **({"timeout": httpx.Timeout(600, connect=5)} if volume_scan else {}),
            ) as upstream:
                if (
                    upstream.status_code == 404
                    and scope["method"] == "GET"
                    and path.startswith("/reports/batches/")
                ):
                    return False  # Previously saved local report link.
                if upstream.status_code in {301, 302, 303, 307, 308, 401, 403}:
                    await JSONResponse(
                        {"detail": "Research service connection needs attention"},
                        status_code=503,
                    )(scope, receive, send)
                    return True
                allowed = {
                    name: value
                    for name, value in upstream.headers.items()
                    if name.lower()
                    in {"content-type", "content-disposition", "retry-after"}
                }
                allowed["Cache-Control"] = "private, no-store"
                await StreamingResponse(
                    upstream.aiter_bytes(),
                    status_code=upstream.status_code,
                    headers=allowed,
                )(scope, receive, tracked_send)
    except ResearchSessionUnavailable as error:
        await JSONResponse({"detail": str(error)}, status_code=503)(
            scope, receive, send
        )
    except (httpx.HTTPError, OSError):
        if started:
            raise RuntimeError("Research response was interrupted") from None
        # A timed-out POST may already have created a job: never retry it here.
        await JSONResponse(
            {
                "detail": (
                    "The volume scan did not return a result. If the research scanner "
                    "is still busy, wait for it to finish before retrying."
                    if volume_scan
                    else "Research service is unavailable. Check Jobs before submitting again."
                )
            },
            status_code=503,
        )(scope, receive, send)
    return True
