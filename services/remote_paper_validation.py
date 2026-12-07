"""Run historical qualification on research compute, using the paper policy."""

import time

import httpx

from core.admin_contract import ADMIN_API_KEY_HEADER
from core.deployment_role import host_role
from core.research_proxy import destination


def connected():
    return host_role() == "paper" and destination() is not None


def request(method, payload=None):
    origin, key = destination()
    path = "run" if method == "POST" else "status"
    try:
        with httpx.Client(
            timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            response = client.request(
                method,
                origin + "/internal/research-validation/" + path,
                headers={ADMIN_API_KEY_HEADER: key},
                json=payload,
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("Invalid validation response")
            return result
    except (httpx.HTTPError, ValueError):
        # Never retry a POST: it might already have started a checkpointed job.
        raise ValueError(
            "Research validation connection unavailable; check status before retrying"
        ) from None


def status(app):
    cached = getattr(app.state, "remote_paper_validation", None)
    now = time.monotonic()
    if cached and now - cached[0] < 5:
        return dict(cached[1])
    try:
        result = request("GET")
    except ValueError:
        # Never qualify entries with stale evidence after a connection failure.
        result = {"status": "unavailable", "worker_alive": False}
    app.state.remote_paper_validation = (now, result)
    return dict(result)


def start(app, payload):
    result = request("POST", payload)
    app.state.remote_paper_validation = (time.monotonic(), result)
    return result
