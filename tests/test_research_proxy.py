import secrets

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount
from starlette.testclient import TestClient

from core import research_proxy as proxy
from core.workbench_web import OwnerWorkbenchAPI


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", secrets.token_hex(32))
    monkeypatch.delenv("TRENDFORGE_RESEARCH_API_URL", raising=False)
    monkeypatch.delenv("TRENDFORGE_RESEARCH_API_HOSTPORT", raising=False)

    async def local(scope, receive, send):
        await JSONResponse({"local": True})(scope, receive, send)

    return TestClient(Starlette(routes=[Mount("/api", app=OwnerWorkbenchAPI(local))]))


def remote(monkeypatch, handler):
    key = secrets.token_hex(32)
    monkeypatch.setenv("TRENDFORGE_RESEARCH_API_URL", "https://research.example")
    monkeypatch.setenv("TRENDFORGE_RESEARCH_API_KEY", key)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        proxy.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
    )
    return key


def test_unconfigured_paper_host_does_not_start_local_job(app):
    r = app.post(
        "/api/reports/backtest", json={}, headers={"x-trendforge-workbench": "1"}
    )
    assert r.status_code == 503 and "No research service" in r.json()["detail"]
    assert app.get("/api/reports/batches").json() == {"local": True}


def test_routes_submission_and_polling_without_browser_credentials(app, monkeypatch):
    requests = []

    def handler(req):
        requests.append(req)
        assert "cookie" not in req.headers and "authorization" not in req.headers
        assert req.headers["X-TrendForge-Admin-Key"] == key
        return httpx.Response(
            202 if req.method == "POST" else 200, json={"batch_id": "remote-batch"}
        )

    key = remote(monkeypatch, handler)
    r = app.post(
        "/api/reports/backtest",
        json={"symbols": ["SBIN"]},
        headers={"x-trendforge-workbench": "1", "Cookie": "owner=private"},
    )
    assert r.status_code == 202
    assert (
        app.get("/api/reports/batches/remote-batch/workbench").json()["batch_id"]
        == "remote-batch"
    )
    assert len(requests) == 2
    assert b"SBIN" in requests[0].content
    assert key not in r.text


def test_auth_and_route_allowlist_precede_proxy(app, monkeypatch):
    remote(monkeypatch, lambda req: pytest.fail("No upstream request"))
    assert app.post("/api/reports/backtest", json={}).status_code == 403
    assert app.post("/api/not-allowed", json={}).status_code == 404


def test_basket_scan_and_saved_state_stay_with_paper_book(app, monkeypatch):
    remote(monkeypatch, lambda req: pytest.fail("Basket must not reach research"))
    assert app.get("/api/workbench/ema-pivot-basket").json() == {"local": True}
    assert app.get("/api/workbench/ema-pivot-basket/saved").json() == {"local": True}
    response = app.post(
        "/api/workbench/ema-pivot-basket?send_to_paper=true",
        json={},
        headers={"x-trendforge-workbench": "1"},
    )
    assert response.json() == {"local": True}


def test_remote_errors_are_not_retried_or_exposed(app, monkeypatch):
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ConnectError("private connection details")

    remote(monkeypatch, handler)
    r = app.post(
        "/api/reports/backtest", json={}, headers={"x-trendforge-workbench": "1"}
    )
    assert r.status_code == 503 and len(calls) == 1
    assert "private connection details" not in r.text


def test_old_reports_fall_back_locally_and_explicit_archive_is_supported(
    app, monkeypatch
):
    remote(monkeypatch, lambda req: httpx.Response(404))
    assert app.get("/api/reports/batches/old-batch/workbench").json() == {"local": True}
    assert app.get("/api/reports/batches?archive=local").json() == {"local": True}


def test_download_headers_are_forwarded_but_cookies_are_not(app, monkeypatch):
    remote(
        monkeypatch,
        lambda req: httpx.Response(
            200,
            content=b"csv-data",
            headers={
                "Content-Type": "text/csv",
                "Content-Disposition": "attachment; filename=trades.csv",
                "Set-Cookie": "bad=value",
            },
        ),
    )
    r = app.get("/api/reports/batches/batch-1/report.csv")
    assert (
        r.content == b"csv-data"
        and "filename=trades.csv" in r.headers["content-disposition"]
    )
    assert "set-cookie" not in r.headers


@pytest.mark.parametrize(
    "url",
    [
        "http://external.example",
        "https://name:" + secrets.token_hex(8) + "@example.com",
        "https://example.com/arbitrary",
        "https://example.com?token=secret",
    ],
)
def test_bad_origins_are_rejected(app, monkeypatch, url):
    monkeypatch.setenv("TRENDFORGE_RESEARCH_API_URL", url)
    with pytest.raises(proxy.RoutingConfigurationError):
        proxy.destination()


def test_release_probe_claim_is_durable_without_creating_missing_book(
    tmp_path, monkeypatch
):
    import sqlite3
    from types import SimpleNamespace

    from services import research_connection_probe as probe

    path = tmp_path / "probe.db"
    monkeypatch.setattr(
        probe, "resolve_storage", lambda: SimpleNamespace(database=path)
    )
    with pytest.raises(sqlite3.OperationalError):
        probe.claim("release")
    assert not path.exists()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)")
    assert probe.claim("release")
    assert not probe.claim("release")


def test_release_probe_queues_once_and_checks_download(tmp_path, monkeypatch, caplog):
    import asyncio
    import sqlite3
    from types import SimpleNamespace

    from services import research_connection_probe as probe

    path = tmp_path / "probe.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)")
    monkeypatch.setattr(
        probe, "resolve_storage", lambda: SimpleNamespace(database=path)
    )
    calls = []

    def handler(req):
        calls.append((req.method, req.url.path))
        if req.method == "POST":
            return httpx.Response(202, json={"batch_id": "batch-test"})
        if req.url.path.endswith("report.csv"):
            return httpx.Response(200, content=b"header\nvalue\n")
        return httpx.Response(200, json={"status": "completed"})

    key = remote(monkeypatch, handler)
    asyncio.run(probe.run("release"))
    asyncio.run(probe.run("release"))
    assert sum(method == "POST" for method, path in calls) == 1
    assert any(path.endswith("report.csv") for _, path in calls)
    assert "status=completed" in caplog.text and key not in caplog.text


def test_new_job_syncs_server_session_before_submission(app, monkeypatch):
    import json

    from services.research_kite_session import SESSION_PATH

    monkeypatch.setenv("TRENDFORGE_RESEARCH_KITE_SESSION_SYNC", "true")
    server_token = secrets.token_hex(16)
    monkeypatch.setenv("KITE_API_KEY", "server-key")
    monkeypatch.setenv("KITE_ACCESS_TOKEN", server_token)
    requests = []

    def handler(req):
        requests.append(req)
        if req.url.path == SESSION_PATH:
            assert json.loads(req.content)["access_token"] == server_token
            return httpx.Response(200, json={"authenticated": True})
        assert server_token not in req.content.decode()
        return httpx.Response(202, json={"batch_id": "session-ready"})

    remote(monkeypatch, handler)
    response = app.post(
        "/api/reports/scan",
        json={"symbols": ["SBIN"]},
        headers={"x-trendforge-workbench": "1"},
    )
    assert response.status_code == 202
    assert [req.url.path for req in requests] == [SESSION_PATH, "/reports/scan"]
    assert server_token not in response.text


def test_session_failure_never_queues_research_job(app, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_RESEARCH_KITE_SESSION_SYNC", "true")
    monkeypatch.setenv("KITE_API_KEY", "server-key")
    monkeypatch.setenv("KITE_ACCESS_TOKEN", secrets.token_hex(16))
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(503, json={"detail": "private failure"})

    remote(monkeypatch, handler)
    response = app.post(
        "/api/reports/scan", json={}, headers={"x-trendforge-workbench": "1"}
    )
    assert response.status_code == 503 and "synchronized" in response.text
    assert len(requests) == 1
    assert "private failure" not in response.text


def test_volume_scan_allows_short_status_polls(app, monkeypatch):
    def handler(request):
        assert request.extensions["timeout"]["read"] == 30
        assert request.extensions["timeout"]["connect"] == 5
        return httpx.Response(200, json={"rows": []})

    remote(monkeypatch, handler)
    monkeypatch.setenv("TRENDFORGE_RESEARCH_KITE_SESSION_SYNC", "false")
    response = app.post(
        "/api/workbench/streak-scan/tf_scan_volume_breakout_2x",
        json={},
        headers={"x-trendforge-workbench": "1"},
    )
    assert response.status_code == 200
    assert app.get("/api/workbench/streak-scan/tf_scan_volume_breakout_2x").status_code == 200
