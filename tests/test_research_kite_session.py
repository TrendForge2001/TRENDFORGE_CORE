"""Daily session rotation must reach isolated research workers safely."""

import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.research_kite_session_router import research_kite_session_router
from services import research_kite_session as session


@pytest.fixture
def credentials(monkeypatch):
    from config import settings

    key, token = secrets.token_hex(8), secrets.token_hex(16)
    monkeypatch.setattr(settings, "KITE_API_KEY", key)
    monkeypatch.setattr(settings, "KITE_ACCESS_TOKEN", "old-session")
    monkeypatch.setenv("KITE_API_KEY", key)
    monkeypatch.setenv("KITE_ACCESS_TOKEN", "old-session")
    return {"api_key": key, "access_token": token}


def test_verified_rotation_updates_parent_and_child_environment(credentials):
    from config import settings

    provider = SimpleNamespace(access_token="old-session", set_access_token=Mock())
    client = SimpleNamespace(profile=Mock(return_value={"user_id": "private"}))
    factory = Mock(return_value=client)
    result = session.accept_session(
        credentials, client_factory=factory, provider_getter=lambda: provider
    )
    assert result == {"authenticated": True, "orders_submitted": 0}
    factory.assert_called_once_with(**credentials)
    provider.set_access_token.assert_called_once_with(credentials["access_token"])
    assert credentials["access_token"] == settings.KITE_ACCESS_TOKEN
    assert (
        session.resolve_kite_environment().values["KITE_ACCESS_TOKEN"]
        == credentials["access_token"]
    )
    assert credentials["access_token"] not in str(result)


def test_failed_rotation_leaves_last_session_intact(credentials):
    from config import settings

    provider = Mock()
    client = SimpleNamespace(
        profile=Mock(side_effect=RuntimeError(credentials["access_token"]))
    )
    with pytest.raises(session.ResearchSessionUnavailable) as error:
        session.accept_session(
            credentials, client_factory=lambda **_: client, provider_getter=provider
        )
    assert credentials["access_token"] not in str(error.value)
    assert settings.KITE_ACCESS_TOKEN == "old-session"
    assert (
        session.resolve_kite_environment().values["KITE_ACCESS_TOKEN"] == "old-session"
    )
    provider.assert_not_called()


def test_mismatched_key_cannot_replace_research_identity(credentials):
    credentials["api_key"] = secrets.token_hex(8)
    with pytest.raises(session.ResearchSessionUnavailable, match="does not match"):
        session.accept_session(credentials, client_factory=Mock())


def test_internal_route_requires_admin_and_research_role(monkeypatch, credentials):
    key = secrets.token_hex(32)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", key)
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    app = FastAPI()
    app.include_router(research_kite_session_router())
    client = TestClient(app)
    assert client.post(session.SESSION_PATH, json=credentials).status_code == 401
    headers = {"X-TrendForge-Admin-Key": key}
    assert (
        client.post(session.SESSION_PATH, json=credentials, headers=headers).status_code
        == 404
    )
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    invalid = client.post(
        session.SESSION_PATH,
        json={"password": credentials["access_token"]},
        headers=headers,
    )
    assert invalid.status_code == 503
    assert credentials["access_token"] not in invalid.text


def test_internal_success_never_returns_credentials(monkeypatch, credentials):
    import api.research_kite_session_router as router

    key = secrets.token_hex(32)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", key)
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    monkeypatch.setattr(
        router,
        "accept_session",
        lambda payload: {"authenticated": True, "orders_submitted": 0},
    )
    app = FastAPI()
    app.include_router(router.research_kite_session_router())
    response = TestClient(app).post(
        session.SESSION_PATH, json=credentials, headers={"X-TrendForge-Admin-Key": key}
    )
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    assert credentials["access_token"] not in response.text


def test_default_rest_client_path_authenticates_before_rotation(
    monkeypatch, credentials
):
    from providers import kite_rest_client

    provider = SimpleNamespace(access_token="old-session", set_access_token=Mock())
    client = SimpleNamespace(profile=Mock(return_value={"user_id": "private"}))
    factory = Mock(return_value=client)
    monkeypatch.setattr(kite_rest_client, "KiteRESTClient", factory)
    assert session.accept_session(credentials, provider_getter=lambda: provider)[
        "authenticated"
    ]
    factory.assert_called_once_with(**credentials)
    client.profile.assert_called_once_with()
