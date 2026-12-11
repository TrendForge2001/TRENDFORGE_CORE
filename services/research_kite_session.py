"""Private, read-only session handoff; credentials never enter jobs or reports."""

import asyncio
import logging
import os
import threading

import httpx

from core.admin_contract import ADMIN_API_KEY_HEADER
from core.deployment_role import host_role, on_render
from core.kite_environment import resolve_kite_environment

LOG = logging.getLogger(__name__)
SESSION_PATH = "/internal/research/kite-session"
_LOCK = threading.Lock()


class ResearchSessionUnavailable(ValueError):
    pass


def sync_enabled():
    return (
        os.getenv(
            "TRENDFORGE_RESEARCH_KITE_SESSION_SYNC", "true" if on_render() else "false"
        ).lower()
        == "true"
    )


async def sync_session(client, origin, key):
    """Use only server settings, never the browser request or a saved job."""
    values = resolve_kite_environment().values
    api_key, token = values["KITE_API_KEY"], values["KITE_ACCESS_TOKEN"]
    if not api_key or not token:
        raise ResearchSessionUnavailable("Reconnect Kite on the paper workspace")
    response = await client.post(
        origin + SESSION_PATH,
        headers={ADMIN_API_KEY_HEADER: key},
        json={"api_key": api_key, "access_token": token},
    )
    if response.status_code != 200:
        raise ResearchSessionUnavailable(
            "Research Kite session could not be synchronized. "
            "Reconnect Kite on the paper workspace and retry."
        )


def accept_session(payload, *, client_factory=None, provider_getter=None):
    """Validate before changing the research process and its child environment."""
    if not isinstance(payload, dict) or set(payload) != {"api_key", "access_token"}:
        raise ValueError("Invalid session")
    if any(
        not isinstance(value, str)
        or not 1 <= len(value) <= 256
        or not value.isascii()
        or any(char.isspace() for char in value)
        for value in payload.values()
    ):
        raise ValueError("Invalid session")
    api_key, token = payload["api_key"], payload["access_token"]
    with _LOCK:
        from config import settings

        if api_key != settings.KITE_API_KEY:
            raise ResearchSessionUnavailable("Research Kite API key does not match")
        if client_factory is None:
            from providers.kite_rest_client import KiteRESTClient

            client_factory = KiteRESTClient
        # No orders: this is only a broker profile authentication request.
        try:
            client_factory(api_key=api_key, access_token=token).profile()
        except Exception:
            raise ResearchSessionUnavailable("Kite authentication failed") from None
        if provider_getter is None:
            from providers.provider_factory import ProviderFactory

            provider_getter = ProviderFactory()._default_kite
        provider = provider_getter()
        if provider.access_token != token:
            provider.set_access_token(token)
        os.environ["KITE_ACCESS_TOKEN"] = token
        settings.KITE_ACCESS_TOKEN = token
    return {"authenticated": True, "orders_submitted": 0}


async def startup_sync():
    """Check the private handoff after each paper-host token update/restart."""
    from core.research_proxy import destination

    try:
        remote = destination()
        if remote is None:
            return
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20, connect=5),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            await sync_session(client, *remote)
        LOG.warning(
            "research_kite_session status=synchronized "
            "authenticated=true orders_submitted=0"
        )
    except Exception:
        LOG.warning("research_kite_session status=unavailable orders_submitted=0")


def start():
    if host_role() == "paper" and sync_enabled():
        return asyncio.create_task(startup_sync(), name="research-kite-session-sync")
    return None
