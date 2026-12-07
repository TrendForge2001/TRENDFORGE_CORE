"""Frozen paper-policy validation travels to research; entries never do."""

from types import SimpleNamespace

import httpx
import pytest

from services import remote_paper_validation as remote
from services.multi_strategy_validation_runtime import start_validation, status


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    monkeypatch.setenv("TRENDFORGE_RESEARCH_API_HOSTPORT", "research:10000")
    monkeypatch.delenv("TRENDFORGE_RESEARCH_API_URL", raising=False)
    monkeypatch.setenv("TRENDFORGE_RESEARCH_API_KEY", "a" * 40)
    return SimpleNamespace(state=SimpleNamespace())


def test_validation_start_and_status_use_research_without_local_worker(
    setup, monkeypatch
):
    calls = []
    result = {"status": "running", "run_id": "remote-validation"}

    def request(method, payload=None):
        calls.append((method, payload))
        return result

    monkeypatch.setattr(remote, "request", request)
    payload = {"universes": ["NIFTY 100"], "admission_policy": {"frozen": True}}
    assert start_validation(setup, scanner_service=None, request=payload) == result
    assert calls == [("POST", payload)]
    assert not hasattr(setup.state, "r7253_validation")
    assert status(setup) == result  # Cached; no GET storm from paper monitors.
    assert len(calls) == 1


def test_connection_failure_never_reuses_qualified_snapshot(setup, monkeypatch):
    setup.state.remote_paper_validation = (0, {"status": "completed", "run_id": "old"})

    def fail(*args):
        raise ValueError("unavailable")

    monkeypatch.setattr(remote, "request", fail)
    assert status(setup)["status"] == "unavailable"
    assert status(setup).get("run_id") is None


def test_transport_sends_only_research_credential_and_does_not_retry(
    setup, monkeypatch
):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["X-TrendForge-Admin-Key"] == "a" * 40
        assert "cookie" not in request.headers
        raise httpx.ReadTimeout("private-host-detail")

    real = httpx.Client
    monkeypatch.setattr(
        remote.httpx,
        "Client",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    with pytest.raises(
        ValueError, match="Research validation connection unavailable"
    ) as exc:
        remote.request("POST", {"capital": 100000})
    assert len(calls) == 1 and "private-host-detail" not in str(exc.value)


def test_research_role_does_not_recurse_into_remote_proxy(setup, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    assert not remote.connected()


def test_internal_endpoint_requires_auth_research_role_and_valid_policy(monkeypatch):
    from fastapi.testclient import TestClient

    from api.admin_auth import require_admin_api_key
    from api.app import create_app
    from tests.test_multi_strategy_validation_api_r72_5_3 import Factory

    app = create_app(Factory())
    client = TestClient(app)
    monkeypatch.setenv("TRENDFORGE_API_AUTH_REQUIRED", "true")
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "a" * 40)
    assert client.get("/internal/research-validation/status").status_code == 401
    app.dependency_overrides[require_admin_api_key] = lambda: True
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    assert client.get("/internal/research-validation/status").status_code == 404
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    assert client.post("/internal/research-validation/run", json={}).status_code == 422
    assert (
        client.post(
            "/internal/research-validation/run", json={"admission_policy": {}}
        ).status_code
        == 409
    )


def test_research_endpoint_keeps_exact_frozen_paper_account_policy(monkeypatch):
    from fastapi.testclient import TestClient

    from api.admin_auth import require_admin_api_key
    from api.app import create_app
    from services.paper_admission_policy import capture
    from services.paper_auto_entry_service import PaperAutoEntryService
    from tests.test_multi_strategy_validation_api_r72_5_3 import Factory

    policy = capture(PaperAutoEntryService(SimpleNamespace(), enabled=False))
    app = create_app(Factory())
    app.dependency_overrides[require_admin_api_key] = lambda: True
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    calls = []

    def start(app, *, scanner_service, request):
        calls.append(request)
        return {"status": "running", "run_id": "qualified-on-research"}

    monkeypatch.setattr(
        "services.multi_strategy_validation_runtime.start_validation", start
    )
    response = TestClient(app).post(
        "/internal/research-validation/run",
        json={"admission_policy": policy, "capital": policy["capital"], "limit": None},
    )
    assert response.status_code == 200
    assert calls[0]["admission_policy"] == policy
    assert calls[0]["limit"] is None
