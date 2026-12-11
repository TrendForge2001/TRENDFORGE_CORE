"""Recover temporary report failures quickly without enabling entries."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from services.stock_report_service import StockReportService

NOW = datetime(2026, 12, 11, 17, tzinfo=ZoneInfo("Asia/Kolkata"))


def test_unavailable_report_recovers_after_short_negative_cache(monkeypatch):
    import services.stock_report_service as module

    clock = [0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    service = StockReportService(lambda: None)
    service._build = Mock(
        side_effect=[
            {
                "candles": [],
                "market_error": {"data_code": "DATA_TEMPORARILY_UNAVAILABLE"},
            },
            {"candles": [{"close": 1300}], "market_error": None},
        ]
    )
    assert not service.build("UBL", now=NOW)["candles"]
    clock[0] = 10
    assert not service.build("UBL", now=NOW)["candles"]
    assert service._build.call_count == 1
    clock[0] = 16
    assert service.build("UBL", now=NOW)["candles"]
    clock[0] = 20
    assert service.build("UBL", now=NOW)["candles"]
    assert service._build.call_count == 2


def test_report_probe_checks_both_horizons_without_logging_provider_bodies(caplog):
    from services.stock_report_probe import run

    service = SimpleNamespace(
        build=Mock(
            return_value={
                "price": {"value": 1300},
                "candles": [{}],
                "technical": {"data_status": "READY"},
                "market_error": None,
                "company": {"status": "available"},
            }
        )
    )
    asyncio.run(run(service, "test-release", "UBL", claim=lambda _: True))
    assert service.build.call_count == 2
    logs = [
        json.loads(r.message.split("stock_report_probe ", 1)[1])
        for r in caplog.records
        if r.message.startswith("stock_report_probe {")
    ]
    assert {row["horizon"] for row in logs} == {"short_term", "long_term"}
    assert all(
        row["status"] == "available" and row["orders_submitted"] == 0 for row in logs
    )


def test_legacy_bulk_validation_cannot_boot_on_paper_host(monkeypatch):
    from services import technical_validation_runtime as runtime

    monkeypatch.setenv("TRENDFORGE_ROLE", "paper")
    monkeypatch.setenv("TRENDFORGE_R715_VALIDATION_RUN_ON_START", "true")
    start = Mock()
    monkeypatch.setattr(runtime, "start_validation", start)
    app = SimpleNamespace(state=SimpleNamespace())
    assert (
        runtime.start_if_configured(app, technical_service=object())["status"]
        == "disabled_for_paper_host"
    )
    start.assert_not_called()
