"""Durable, owner-requested basket scans independent of browser lifetime."""

import asyncio
import json
import logging
import sqlite3
import threading
from contextlib import suppress
from datetime import UTC, date, datetime
from uuid import UUID

from core.deployment_role import host_role

LOG = logging.getLogger(__name__)
TABLE = "basket_scan_jobs"
ACTIVE = ("queued", "running")


def job_status(database, run_id):
    if not database.fetchone(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
    ):
        return None
    row = database.fetchone(f"SELECT status FROM {TABLE} WHERE run_id=?", (run_id,))
    return row["status"] if row else None


class BasketScanWorker:
    def __init__(self, database_getter, scope_getter, batch_runner):
        self.database_getter = database_getter
        self.scope_getter = scope_getter
        self.batch_runner = batch_runner
        self._task = None
        self._stopping = False
        self._wake = None
        self._context = threading.local()
        self._lock = threading.RLock()

    def _db(self):
        db = self.database_getter()
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {TABLE} (run_id TEXT PRIMARY KEY, "
            "status TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        return db

    def status(self, run_id=None):
        db = self._db()
        row = (
            db.fetchone(f"SELECT payload FROM {TABLE} WHERE run_id=?", (str(run_id),))
            if run_id
            else db.fetchone(
                f"SELECT payload FROM {TABLE} ORDER BY CASE "
                "WHEN status IN ('queued','running') THEN 0 ELSE 1 END, "
                "updated_at DESC, rowid DESC LIMIT 1"
            )
        )
        return json.loads(row["payload"]) if row else {"status": "idle", "offset": 0}

    def _save(self, state):
        state = {**state, "updated_at": datetime.now(UTC).isoformat()}
        self._db().execute(
            f"UPDATE {TABLE} SET status=?, payload=?, updated_at=? WHERE run_id=?",
            (state["status"], json.dumps(state), state["updated_at"], state["run_id"]),
        )
        return state

    def owns_scan(self):
        return (
            self._db().fetchone(
                f"SELECT run_id FROM {TABLE} "
                "WHERE status IN ('queued','running','paused') LIMIT 1"
            )
            is not None
        )

    @property
    def inside_batch(self):
        return bool(getattr(self._context, "worker", False))

    def queue(self, request_id, send_to_paper, strategy_id=None):
        if host_role() not in {"paper", "combined"}:
            raise ValueError("Basket scans require the paper workspace")
        from core.storage_config import production_runtime_enabled, storage_health

        if production_runtime_enabled() and not storage_health()["verified_persistent"]:
            raise ValueError("Background scans require verified persistent storage")
        run_id = str(UUID(str(request_id)))
        db = self._db()
        existing = self.status(run_id)
        if existing.get("run_id"):
            return existing  # A repeated POST never starts another scan.
        scope = self.scope_getter(
            **({"strategy_id": strategy_id} if strategy_id else {})
        )
        if not isinstance(scope, dict) or not scope.get("count"):
            raise ValueError("Basket membership is unavailable")
        state = dict(
            run_id=run_id,
            status="queued",
            offset=0,
            scope=scope,
            send_to_paper=send_to_paper,
            error=None,
            updated_at=datetime.now(UTC).isoformat(),
        )
        try:
            result = db.execute(
                f"INSERT INTO {TABLE}(run_id,status,payload,updated_at) "
                f"SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM {TABLE} "
                "WHERE status IN ('queued','running'))",
                (run_id, "queued", json.dumps(state), state["updated_at"]),
            )
        except sqlite3.IntegrityError:
            return self.status(run_id)
        if result.rowcount != 1:
            raise ValueError(
                "A basket scan is already running. Open its progress instead."
            )
        return state

    def control(self, run_id, action):
        with self._lock:
            state = self.status(str(run_id))
            if not state.get("run_id"):
                raise ValueError("Basket scan not found")
            if action == "pause" and state["status"] in ACTIVE:
                return self._save({**state, "status": "paused"})
            if action == "resume" and state["status"] in {"paused", "failed"}:
                scope = self.scope_getter(
                    **(
                        {"strategy_id": state["scope"]["strategy_id"]}
                        if state["scope"].get("strategy_id")
                        else {}
                    )
                )
                if any(
                    scope.get(key) != state["scope"].get(key)
                    for key in (
                        "candle_at",
                        "revision",
                        "basket_policy_version",
                        "strategy_id",
                    )
                ):
                    raise ValueError(
                        "Membership, session or basket rules changed. "
                        "Start a fresh scan."
                    )
                # Conditional UPDATE is atomic across concurrent owner requests.
                result = self._db().execute(
                    f"UPDATE {TABLE} SET status='queued' WHERE run_id=? "
                    f"AND NOT EXISTS (SELECT 1 FROM {TABLE} "
                    "WHERE status IN ('queued','running'))",
                    (str(run_id),),
                )
                if result.rowcount != 1:
                    raise ValueError("Another basket scan is already running")
                return self._save({**state, "status": "queued", "error": None})
            raise ValueError("This basket scan cannot accept that action")

    def _batch(self, state):
        self._context.worker = True
        try:
            return self.batch_runner(
                **(
                    {"strategy_id": state["scope"]["strategy_id"]}
                    if state["scope"].get("strategy_id")
                    else {}
                ),
                revision=state["scope"]["revision"],
                candle_at=date.fromisoformat(state["scope"]["candle_at"]),
                offset=state["offset"],
                run_id=state["run_id"],
                send_to_paper=state["send_to_paper"] and state["offset"] == 0,
            )
        finally:
            self._context.worker = False

    async def step(self):
        with self._lock:
            row = self._db().fetchone(
                f"SELECT payload FROM {TABLE} "
                "WHERE status IN ('queued','running') ORDER BY updated_at LIMIT 1"
            )
            if not row:
                return False
            state = json.loads(row["payload"])
            if state["offset"] >= state["scope"]["count"]:
                self._save({**state, "status": "completed"})
                return True
            self._save({**state, "status": "running"})
        try:
            result = await asyncio.to_thread(self._batch, state)
            count = len(result["rows"])
            if not 0 < count <= state["scope"]["page_size"]:
                raise ValueError("Invalid batch progress")
            with self._lock:
                current = self.status(state["run_id"])
                offset = state["offset"] + count
                # A Pause received during I/O remains paused even after this batch.
                status = (
                    "paused"
                    if current["status"] == "paused"
                    else "completed"
                    if offset >= state["scope"]["count"]
                    else "running"
                )
                self._save(
                    {**current, "offset": offset, "status": status, "error": None}
                )
        except Exception as error:
            waiting = getattr(
                error, "status_code", None
            ) == 409 and "Another Streak scan" in str(getattr(error, "detail", ""))
            with self._lock:
                current = self.status(state["run_id"])
                self._save(
                    {
                        **current,
                        "status": "paused"
                        if current["status"] == "paused"
                        else "queued"
                        if waiting
                        else "failed",
                        "error": None
                        if waiting
                        else "Scan interrupted. Check data connection, then resume. "
                        "If the session or rules changed, start a fresh scan.",
                    }
                )
            if waiting:
                await asyncio.sleep(2)
            else:
                LOG.warning(
                    "basket_background_scan status=interrupted run=%s", state["run_id"]
                )
        return True

    async def start(self):
        if host_role() not in {"paper", "combined"} or self._task:
            return
        self._stopping = False
        self._wake = asyncio.Event()

        async def loop():
            while not self._stopping:
                try:
                    worked = await self.step()
                except Exception:
                    worked = False
                    LOG.warning("basket_background_scan status=storage_unavailable")
                if not worked:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._wake.wait(), timeout=2)
                    self._wake.clear()

        self._task = asyncio.create_task(loop(), name="durable-basket-scan")

    async def stop(self):
        self._stopping = True
        if self._wake:
            self._wake.set()
        if self._task:
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=25)
            except TimeoutError:
                return False  # Persisted offset is recovered idempotently next boot.
        return True
