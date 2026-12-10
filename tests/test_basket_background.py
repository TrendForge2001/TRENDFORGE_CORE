"""Durable background execution, pause safety, recovery and owner-only control."""

import asyncio
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.workbench_router import workbench_router
from core.database import initialize_database
from database.database import Database
from services import ema_pivot_basket as basket
from services.basket_paper_plan import VERSION
from services.basket_scan_worker import BasketScanWorker, job_status


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    monkeypatch.setenv("TRENDFORGE_PRODUCTION_RUNTIME", "false")
    path = str(tmp_path / "jobs.db")
    initialize_database(path)
    db = Database(path)
    scope = dict(
        count=6,
        page_size=5,
        revision="a" * 64,
        candle_at="2026-12-09",
        basket_policy_version=VERSION,
    )
    calls = []

    def batch(**kwargs):
        calls.append(kwargs)
        saved = basket.saved_basket(db)
        active = saved.get("active") or saved.get("completed")
        if (
            active
            and active["id"] == kwargs["run_id"]
            and len(active["rows"]) > kwargs["offset"]
        ):
            return {"rows": active["rows"][kwargs["offset"] : kwargs["offset"] + 5]}
        count = min(5, scope["count"] - kwargs["offset"])
        rows = [
            dict(symbol=f"S{kwargs['offset'] + i}", status="candidate")
            for i in range(count)
        ]
        original = (
            active["scope"]
            if active
            else {
                **scope,
                "paper_requested_at": "2026-12-10T09:00:00+05:30"
                if kwargs["send_to_paper"]
                else None,
            }
        )
        basket.save_batch(db, saved, kwargs["run_id"], original, kwargs["offset"], rows)
        return {"rows": rows}

    worker = BasketScanWorker(lambda: db, lambda: scope.copy(), batch)
    yield SimpleNamespace(db=db, worker=worker, scope=scope, batch=batch, calls=calls)
    db.close()


def test_server_finishes_after_client_disconnect_and_recovers_checkpoint(setup):
    env = setup
    request_id = uuid4()
    first = env.worker.queue(request_id, True)
    assert env.worker.queue(request_id, False) == first
    asyncio.run(env.worker.step())
    assert env.worker.status()["offset"] == 5
    # A new worker process reads the saved job without re-authorizing paper.
    resumed = BasketScanWorker(lambda: env.db, lambda: env.scope, env.batch)
    asyncio.run(resumed.step())
    assert resumed.status()["status"] == "completed"
    assert resumed.status()["offset"] == 6
    assert [call["send_to_paper"] for call in env.calls] == [True, False]
    assert len(basket.saved_basket(env.db)["completed"]["rows"]) == 6
    assert job_status(env.db, str(request_id)) == "completed"


def test_pause_during_last_batch_never_becomes_completed_or_paper_ready(setup):
    env = setup
    env.scope["count"] = 1
    entered, release = threading.Event(), threading.Event()
    original = env.worker.batch_runner

    def blocked(**kwargs):
        entered.set()
        assert release.wait(5)
        return original(**kwargs)

    env.worker.batch_runner = blocked
    job = env.worker.queue(uuid4(), True)

    async def scenario():
        task = asyncio.create_task(env.worker.step())
        assert await asyncio.to_thread(entered.wait, 5)
        env.worker.control(job["run_id"], "pause")
        release.set()
        await task

    asyncio.run(scenario())
    assert env.worker.status()["status"] == "paused"
    assert env.worker.status()["offset"] == 1
    assert basket.saved_basket(env.db)["paper"]
    assert job_status(env.db, job["run_id"]) == "paused"
    env.worker.control(job["run_id"], "resume")
    asyncio.run(env.worker.step())
    assert env.worker.status()["status"] == "completed"


def test_one_active_job_and_changed_session_blocks_resume(
    setup,
):
    env = setup
    job = env.worker.queue(uuid4(), False)
    with pytest.raises(ValueError, match="already running"):
        env.worker.queue(uuid4(), True)
    env.worker.control(job["run_id"], "pause")
    env.scope["candle_at"] = "2026-12-10"
    with pytest.raises(ValueError, match="changed"):
        env.worker.control(job["run_id"], "resume")


def test_restart_between_batch_save_and_job_progress_does_not_duplicate_rows(setup):
    env = setup
    job = env.worker.queue(uuid4(), True)
    env.batch(
        revision=job["scope"]["revision"],
        candle_at=None,
        offset=0,
        run_id=job["run_id"],
        send_to_paper=True,
    )
    assert env.worker.status()["offset"] == 0
    asyncio.run(env.worker.step())
    assert env.worker.status()["offset"] == 5
    assert len(basket.saved_basket(env.db)["active"]["rows"]) == 5


def test_job_routes_require_auth_and_validate_payload(setup, monkeypatch):
    env = setup
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "a" * 40)
    app = FastAPI()
    app.include_router(
        workbench_router(lambda: SimpleNamespace(repository=SimpleNamespace(db=env.db)))
    )
    client = TestClient(app)
    assert client.get("/workbench/ema-pivot-basket/jobs").status_code == 401
    assert (
        client.post(
            "/workbench/ema-pivot-basket/jobs", json={"request_id": str(uuid4())}
        ).status_code
        == 401
    )
    headers = {"X-TrendForge-Admin-Key": "a" * 40}
    assert (
        client.post(
            "/workbench/ema-pivot-basket/jobs",
            headers=headers,
            json={"request_id": str(uuid4()), "send_to_paper": "false"},
        ).status_code
        == 422
    )
    assert (
        client.get("/workbench/ema-pivot-basket/jobs", headers=headers).json()["status"]
        == "idle"
    )


def test_research_host_cannot_launch_paper_basket_worker(setup, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    with pytest.raises(ValueError, match="paper workspace"):
        setup.worker.queue(uuid4(), True)


def test_connection_health_exposes_only_authentication():
    app = FastAPI()
    app.include_router(
        workbench_router(
            lambda: None,
            quote_getter=lambda: SimpleNamespace(
                health=lambda: {
                    "authenticated": True,
                    "extra_health_field": "not-returned",
                }
            ),
        )
    )
    app.dependency_overrides[
        __import__(
            "api.admin_auth", fromlist=["require_admin_api_key"]
        ).require_admin_api_key
    ] = lambda: None
    with TestClient(app) as client:
        assert client.get("/workbench/connection").json() == {"authenticated": True}
