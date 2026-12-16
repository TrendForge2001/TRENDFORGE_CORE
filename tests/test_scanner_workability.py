"""Qualification counts must distinguish joint gates, missing data and admission."""

import base64
import io

from openpyxl import load_workbook

from scanner.netvol_ema_rsi_pivot import STRATEGY_ID
from services.research_report import build_report
from services.scanner_workability import GATES, entry_gate_summary


def row(failed=(), **extra):
    return {
        "symbol": "TEST",
        "strategy_id": STRATEGY_ID,
        "data_status": "READY",
        "execution_eligible": False,
        **{"gate_" + gate: gate not in failed for gate in GATES[STRATEGY_ID]},
        **extra,
    }


def test_independent_passes_do_not_imply_joint_qualification():
    rows = [
        row(("buying_volume",)),
        row(("pivot_reclaim",)),
        row(execution_eligible=True),
    ]
    (summary,) = entry_gate_summary(rows, STRATEGY_ID)
    assert summary["all_conditions_passed"] == 1
    assert summary["entry_eligible"] == 1
    gates = {r["gate"]: r for r in summary["gates"]}
    assert gates["buying_volume"]["passed"] == 2
    assert gates["pivot_reclaim"]["passed"] == 2
    assert gates["pivot_reclaim"]["remaining_after_gate"] == 1
    assert gates["pivot_reclaim"]["first_failure"] == 1


def test_unknown_missing_and_warmup_are_not_counted_as_market_rejections():
    values = [
        row(("native_indicator_warmup", "buying_volume"), data_status="WARMING_UP"),
        {"symbol": "MISSING", "signal": "ERROR", "data_status": "UNAVAILABLE"},
        row(data_status="STALE"),
    ]
    (summary,) = entry_gate_summary(values, STRATEGY_ID)
    assert (summary["warming_up"], summary["unavailable"], summary["stale"]) == (
        1,
        1,
        1,
    )
    assert summary["all_conditions_passed"] == 1
    assert summary["entry_eligible"] == 0
    volume = next(g for g in summary["gates"] if g["gate"] == "buying_volume")
    assert volume["not_evaluated"] == 1
    assert volume["first_failure"] == 0
    assert volume["failed"] == 1


def test_no_history_reports_unknown_gates_and_never_silently_disappears():
    (summary,) = entry_gate_summary(
        [{"signal": "ERROR", "data_status": "UNAVAILABLE"}], STRATEGY_ID
    )
    assert summary["unavailable"] == 1
    assert summary["all_conditions_passed"] == 0
    assert all(g["not_evaluated"] == 1 and g["failed"] == 0 for g in summary["gates"])


def test_different_strategies_and_old_rows_are_not_mixed_or_invented():
    rows = [
        row(),
        {"strategy_id": "tf_macd_momentum_turn", "gate_native_indicator_warmup": False},
    ]
    summaries = entry_gate_summary(rows, STRATEGY_ID)
    assert len(summaries) == 2
    assert summaries[0]["all_conditions_passed"] == 1
    assert summaries[1]["all_conditions_passed"] == 0
    assert entry_gate_summary([{"symbol": "OLD"}], "legacy") == []


def test_scan_json_and_excel_export_same_gate_breakdown_without_changing_signals():
    result = {
        "run_id": "workability",
        "strategy_id": STRATEGY_ID,
        "results": [
            {
                "symbol": "TEST",
                "signal": "WAIT",
                "research_setup": True,
                "technical_evidence": {
                    g: g != "buying_volume" for g in GATES[STRATEGY_ID]
                },
                "data_status": "READY",
            }
        ],
    }
    report = build_report(result, kind="scan")
    assert report["rows"][0]["signal"] == "WAIT"
    assert report["entry_gate_summary"][0]["all_conditions_passed"] == 0
    book = load_workbook(
        io.BytesIO(base64.b64decode(report["xlsx_base64"])), read_only=True
    )
    values = list(book["Entry Gate Breakdown"].values)
    assert len(values) == 7
    assert values[4][1] == "buying_volume"
    assert values[4][-1] == 0


def test_legacy_scan_details_gain_summary_without_rewriting_saved_report(monkeypatch):
    import secrets
    from copy import deepcopy
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.research_reports_router import research_reports_router

    key = secrets.token_hex(32)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", key)
    saved = {
        "kind": "scan",
        "strategy_id": STRATEGY_ID,
        "report": {"report_type": "scanner_indicator_snapshot", "rows": [row()]},
    }
    manager = SimpleNamespace(repository=SimpleNamespace(get=lambda _: deepcopy(saved)))
    app = FastAPI()
    app.include_router(
        research_reports_router(app, lambda: None, manager_factory=lambda _: manager)
    )
    with TestClient(app) as client:
        response = client.get(
            "/reports/batches/old/workbench", headers={"X-TrendForge-Admin-Key": key}
        )
    assert response.status_code == 200
    assert (
        response.json()["report"]["entry_gate_summary"][0]["all_conditions_passed"] == 1
    )
    assert "entry_gate_summary" not in saved["report"]
