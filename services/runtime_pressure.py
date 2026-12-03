"""Lightweight in-process metrics. Published only on authenticated diagnostics."""

import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

CGROUP = Path("/sys/fs/cgroup")
LOG = logging.getLogger(__name__)


def container_sample(root=CGROUP):
    """Cgroup v2 totals include every research/UI child in the container."""

    def integer(name):
        try:
            value = int((root / name).read_text().strip())
            return value if value >= 0 else None
        except (OSError, ValueError):
            return None

    usage, limit = integer("memory.current"), integer("memory.max")
    try:
        stats = dict(
            line.split() for line in (root / "cpu.stat").read_text().splitlines()
        )
        cpu = int(stats["usage_usec"]) / 1_000_000
    except (OSError, ValueError, KeyError):
        cpu = None
    try:
        quota, period = (root / "cpu.max").read_text().split()
        cores = int(quota) / int(period)
    except (OSError, ValueError, ZeroDivisionError):
        cores = None
    return {
        "container_memory_bytes": usage,
        "container_memory_limit_bytes": limit,
        "container_cpu_seconds": cpu,
        "container_cpu_limit_cores": cores,
    }


class PressureTracker:
    def __init__(self):
        self.since = {}
        self.alerted = {}
        self.peaks = {}

    def update(self, sample, now):
        for key in (
            "container_memory_bytes",
            "container_cpu_cores",
            "event_loop_lag_ms",
        ):
            if sample.get(key) is not None:
                self.peaks[key] = max(sample[key], self.peaks.get(key, 0))
        used, limit = (
            sample.get("container_memory_bytes"),
            sample.get("container_memory_limit_bytes"),
        )
        cpu, cores = (
            sample.get("container_cpu_cores"),
            sample.get("container_cpu_limit_cores"),
        )
        high = {
            "memory": used is not None
            and limit is not None
            and limit > 0
            and used / limit >= 0.85,
            "cpu": cpu is not None and cpu >= (0.8 * cores if cores else 0.4),
        }
        alerts = []
        for kind, active in high.items():
            if not active:
                self.since.pop(kind, None)
                self.alerted.pop(kind, None)
                continue
            self.since.setdefault(kind, now)
            if (
                now - self.since[kind] >= 600
                and now - self.alerted.get(kind, float("-inf")) >= 1800
            ):
                alerts.append(kind)
                self.alerted[kind] = now
        return alerts


def persist_peaks(peaks):
    from core.storage_config import resolve_storage

    path = resolve_storage().database
    if not path.is_file():
        return
    with (
        closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=1)
        ) as db,
        db,
    ):
        row = db.execute(
            "SELECT value FROM settings WHERE key=?", ("runtime.pressure.peaks",)
        ).fetchone()
        previous = json.loads(row[0]) if row else {}
        if not isinstance(previous, dict):
            raise ValueError("Invalid persisted runtime peaks")
        merged = dict(previous)
        for key, value in peaks.items():
            merged[key] = max(value, previous.get(key, 0))
        db.execute(
            "INSERT INTO settings(key,value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("runtime.pressure.peaks", json.dumps(merged)),
        )
    return merged


def notify(state, kind):
    factory = getattr(state, "application_factory", None)
    getter = getattr(factory, "notification_center_service", None)
    if callable(getter):
        getter().system_alert(
            event_type="runtime_pressure",
            severity="WARNING",
            title="Sustained container resource pressure",
            message=(
                f"Container {kind} pressure has persisted for at least ten minutes."
            ),
            dedupe_key=f"runtime-pressure-{kind}-{int(time.time() // 1800)}",
            deliver=True,
        )


async def observe(state):
    clock = asyncio.get_running_loop()
    last, cpu = clock.time(), time.process_time()
    previous_container = container_sample()
    tracker = PressureTracker()
    last_saved = last
    while True:
        await asyncio.sleep(2)
        now, current = clock.time(), time.process_time()
        elapsed = now - last
        try:
            rss = int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf(
                "SC_PAGE_SIZE"
            )
        except (OSError, ValueError, IndexError, AttributeError):
            rss = None
        state.runtime_pressure = dict(
            process_rss_bytes=rss,
            process_cpu_cores=(current - cpu) / elapsed,
            event_loop_lag_ms=max(0, elapsed - 2) * 1000,
        )
        sample = container_sample()
        total, previous = (
            sample.get("container_cpu_seconds"),
            previous_container.get("container_cpu_seconds"),
        )
        sample["container_cpu_cores"] = (
            max(0, total - previous) / elapsed
            if total is not None and previous is not None
            else None
        )
        state.runtime_pressure.update(sample)
        alerts = tracker.update(state.runtime_pressure, now)
        state.runtime_pressure["observed_peaks"] = dict(tracker.peaks)
        if now - last_saved >= 60:
            try:
                persisted = await asyncio.to_thread(persist_peaks, tracker.peaks)
                if persisted:
                    tracker.peaks.update(persisted)
            except (OSError, TypeError, ValueError, sqlite3.Error):
                LOG.warning("Runtime pressure peak persistence unavailable")
            last_saved = now
        for kind in alerts:
            try:
                await asyncio.to_thread(notify, state, kind)
            except Exception:
                LOG.warning("Runtime pressure notification unavailable")
        previous_container = sample
        last, cpu = now, current
