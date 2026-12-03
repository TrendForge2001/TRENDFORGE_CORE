import ast
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from core.deployment_role import research_allowed, validate_host_role
from indicators.ema_pivot import wilder_rsi14
from indicators.momentum import MomentumIndicators
from scripts.check_deploy_window import check_window
from services.market_day_operations_service import MarketDayOperationsService
from services.research_worker import address_space_budget
from services.runtime_pressure import PressureTracker, container_sample


def test_cgroup_includes_children_and_handles_unlimited_or_missing(tmp_path):
    for name, value in {
        "memory.current": "400",
        "memory.max": "512",
        "cpu.stat": "usage_usec 3000000\n",
        "cpu.max": "50000 100000",
    }.items():
        (tmp_path / name).write_text(value)
    assert container_sample(tmp_path) == {
        "container_memory_bytes": 400,
        "container_memory_limit_bytes": 512,
        "container_cpu_seconds": 3,
        "container_cpu_limit_cores": 0.5,
    }
    (tmp_path / "memory.max").write_text("max")
    (tmp_path / "cpu.max").write_text("max 100000")
    assert container_sample(tmp_path)["container_memory_limit_bytes"] is None
    assert container_sample(tmp_path)["container_cpu_limit_cores"] is None
    assert container_sample(tmp_path / "missing")["container_memory_bytes"] is None


def test_sustained_pressure_recovers_and_preserves_peak():
    tracker = PressureTracker()
    high = dict(
        container_memory_bytes=90,
        container_memory_limit_bytes=100,
        container_cpu_cores=0.45,
        container_cpu_limit_cores=0.5,
    )
    assert tracker.update(high, 0) == []
    assert tracker.update(high, 599) == []
    assert tracker.update(high, 600) == ["memory", "cpu"]
    assert tracker.update(high, 601) == []
    assert (
        tracker.update(
            dict(
                container_memory_bytes=20,
                container_memory_limit_bytes=100,
                container_cpu_cores=0,
            ),
            602,
        )
        == []
    )
    assert tracker.update(high, 603) == []
    assert tracker.update(high, 1203) == ["memory", "cpu"]
    assert tracker.peaks["container_memory_bytes"] == 90


def test_role_isolation_and_bad_configuration(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", "true")
    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    monkeypatch.setenv("TRENDFORGE_RESEARCH_EXECUTION", "enabled")
    assert not research_allowed()
    monkeypatch.setenv("TRENDFORGE_ROLE", "research")
    with pytest.raises(ValueError, match="cloud paper"):
        validate_host_role()
    monkeypatch.setenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", "false")
    assert research_allowed()


def test_research_memory_budget_reserves_parent_headroom():
    mib = 1024**2
    assert (
        address_space_budget(
            2048,
            {
                "container_memory_limit_bytes": 2048 * mib,
                "container_memory_bytes": 512 * mib,
            },
        )
        == 1472 * mib
    )
    with pytest.raises(ValueError, match="headroom"):
        address_space_budget(
            2048,
            {
                "container_memory_limit_bytes": 512 * mib,
                "container_memory_bytes": 400 * mib,
            },
        )
    with pytest.raises(ValueError):
        address_space_budget(0, {})


@pytest.mark.parametrize(
    "clock,blocked",
    [("08:44", False), ("08:45", True), ("15:44", True), ("15:45", False)],
)
def test_protected_deploy_window(clock, blocked):
    now = datetime.fromisoformat(f"2026-12-03T{clock}:00").replace(
        tzinfo=ZoneInfo("Asia/Kolkata")
    )
    if blocked:
        with pytest.raises(ValueError, match="blocked"):
            check_window(now)
    else:
        check_window(now)


def test_registry_rsi_alias_is_wilder_rsi():
    close = pd.Series([100 + ((i * 7) % 19) - i / 5 for i in range(90)])
    result = MomentumIndicators.add_rsi(pd.DataFrame({"close": close}))
    pd.testing.assert_series_equal(
        result.RSI_14, wilder_rsi14(close), check_names=False
    )
    pd.testing.assert_series_equal(result.RSI, result.RSI_14, check_names=False)


@pytest.mark.parametrize(
    "status,expected",
    [
        ("missed_window", True),
        ("degraded", True),
        ("satisfied", False),
        ("not_required", False),
        ("pending", False),
    ],
)
def test_morning_watchdog_only_alerts_on_missing_evidence(status, expected):
    center = Mock()
    fake = SimpleNamespace(
        external_contract=lambda *args, **kwargs: {
            "status": status,
            "date_ist": "2026-12-03",
        },
        notification_center=center,
    )
    now = datetime(2026, 12, 3, 9, 20, tzinfo=ZoneInfo("Asia/Kolkata"))
    MarketDayOperationsService.morning_watchdog(fake, now=now)
    assert center.system_alert.called is expected
    if expected:
        assert center.system_alert.call_args.kwargs["deliver"] is True
        MarketDayOperationsService.morning_watchdog(fake, now=now)
        assert center.system_alert.call_count == 1
    center.reset_mock()
    MarketDayOperationsService.morning_watchdog(fake, now=now.replace(minute=19))
    center.system_alert.assert_not_called()


def test_low_level_packages_do_not_import_runtime_layers():
    root = Path(__file__).resolve().parents[1]
    forbidden = {
        "core": {"api", "webapp", "scripts"},
        "database": {"api", "services", "webapp", "scripts"},
        "models": {"api", "engines", "services", "webapp", "scripts"},
        "providers": {"api", "services", "webapp", "scripts"},
        "services": {"api", "webapp", "scripts"},
    }
    errors = []
    for package, banned in forbidden.items():
        for path in (root / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                names = (
                    [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else [alias.name for alias in node.names]
                    if isinstance(node, ast.Import)
                    else []
                )
                for name in names:
                    if name.split(".")[0] in banned:
                        errors.append(f"{path.relative_to(root)}:{node.lineno}: {name}")
    assert not errors, "\n".join(errors)


def test_pressure_peaks_survive_restart_and_partial_samples(tmp_path, monkeypatch):
    import json
    import sqlite3
    from contextlib import closing

    from core import storage_config
    from services.runtime_pressure import persist_peaks

    path = tmp_path / "peaks.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
    monkeypatch.setattr(
        storage_config, "resolve_storage", lambda: SimpleNamespace(database=path)
    )
    persist_peaks({"container_memory_bytes": 200, "container_cpu_cores": 0.5})
    assert persist_peaks({"container_memory_bytes": 100}) == {
        "container_memory_bytes": 200,
        "container_cpu_cores": 0.5,
    }
    with closing(sqlite3.connect(path)) as db:
        result = json.loads(db.execute("SELECT value FROM settings").fetchone()[0])
    assert result["container_cpu_cores"] == 0.5
    assert result["container_memory_bytes"] == 200
