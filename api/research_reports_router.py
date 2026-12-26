"""Protected persistent research batches and automatically generated reports."""

import base64
import json
import logging
import os
import re
import threading
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from starlette.responses import JSONResponse

from api.admin_auth import require_admin_api_key
from core.deployment_role import on_render
from core.storage_config import storage_health
from models.research_request import ResearchRequest
from scanner.positional_core import research_key, weekly_yearly
from services.cloud_workload_gate import CloudWorkloadBusy
from services.research_batches import ResearchBatchManager, ResearchQueueFull


def research_reports_router(
    app, technical_getter, *, manager_factory=ResearchBatchManager
):
    router = APIRouter(prefix="/reports", dependencies=[Depends(require_admin_api_key)])
    control = threading.Lock()

    def manager():
        with control:
            if not hasattr(app.state, "research_batches"):
                if str(os.getenv("WEB_CONCURRENCY", "1")) != "1":
                    raise HTTPException(
                        503, "Research reports require one application worker"
                    )
                try:
                    app.state.research_batches = manager_factory(technical_getter())
                except Exception as error:
                    raise HTTPException(503, "Report storage is unavailable") from error
            return app.state.research_batches

    app.state.research_manager_getter = manager

    @router.post("/{kind}", status_code=202)
    def submit(kind: Literal["scan", "backtest"], request: ResearchRequest):
        payload = request.model_dump(exclude_none=True)
        overrides = {
            "initial_capital",
            "risk_fraction",
            "max_positions",
            "move_stop_after_partial",
        }
        if kind == "scan" and payload.keys() & (
            overrides | {"cost_bps", "slippage_bps"}
        ):
            raise HTTPException(422, "Backtest parameters require a backtest")
        from scanner import positional_core

        if (
            positional_core.finalized()
            and request.move_stop_after_partial is True
            and any(
                key in positional_core.FLAGSHIPS
                for key in (request.strategy_ids or [request.strategy_id])
            )
        ):
            raise HTTPException(422, "Flagship partial stop locks remain off")
        if payload.keys() & overrides:
            from backtest.expansion_risk_profile import RISK_SIZED
            from scanner.approved_strategies import active

            if not all(
                active(key)
                or key in RISK_SIZED
                or weekly_yearly(key)
                or research_key(key)
                for key in (request.strategy_ids or [request.strategy_id])
            ):
                raise HTTPException(
                    422, "Account overrides require an approved horizon strategy"
                )
            if (
                request.max_positions is not None
                and request.max_positions > 3
                and not all(
                    key in RISK_SIZED
                    for key in (request.strategy_ids or [request.strategy_id])
                )
            ):
                raise HTTPException(
                    422, "Five positions are limited to risk-sized research"
                )
            if (
                request.move_stop_after_partial is not None
                and not all(
                    key in RISK_SIZED
                    for key in (request.strategy_ids or [request.strategy_id])
                )
                and request.horizon not in {"medium_term", "long_term"}
            ):
                raise HTTPException(422, "Moving the stop requires partial exits")
        try:
            batch = manager().submit(kind, payload)
            return {
                **{
                    key: batch[key]
                    for key in ("batch_id", "kind", "status", "created_at")
                },
                "partition_count": len(batch["request"].get("partitions") or [None]),
            }
        except ResearchQueueFull as exc:
            raise HTTPException(429, str(exc), headers={"Retry-After": "10"}) from None
        except CloudWorkloadBusy as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except HTTPException:
            raise
        except Exception as error:
            from services.research_failure import failure_diagnostic

            diagnostic = failure_diagnostic(error, "starting")
            logging.getLogger(__name__).error(
                "research_submission_failure diagnostic=%s",
                json.dumps(diagnostic, sort_keys=True),
            )
            raise HTTPException(
                503,
                "Research batch could not be started",
                headers={"X-Error-Reference": diagnostic["reference"]},
            ) from error

    app.state.submit_research_batch = submit

    @router.get("/batches")
    def batches(
        kind: Literal["scan", "backtest"] | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        stock_list: str | None = Query(default=None, max_length=80),
        completed_only: bool = False,
        primary_only: bool = False,
    ):
        return {
            "batches": manager().repository.latest(
                kind,
                limit,
                offset,
                stock_list=stock_list,
                completed_only=completed_only,
                primary_only=primary_only,
            )
        }

    @router.post("/batches/{batch_id}/cancel")
    def cancel_batch(batch_id: str):
        try:
            return manager().cancel(batch_id)
        except ValueError:
            raise HTTPException(404, "Research batch not found") from None

    @router.get("/storage")
    def report_storage():
        worker = manager()
        return {
            "runtime": "render" if on_render() else "local",
            "mode": (
                "persistent_cloud"
                if on_render() and worker.archive is not None
                else "pc_files"
                if worker.archive is not None
                else "temporary_cloud"
            ),
            "archive_path": str(worker.archive.root)
            if worker.archive is not None
            else None,
            "recovery": worker.archive_recovery,
            "seed_recovery": worker.seed_recovery,
            "storage_health": storage_health(),
            "execution": "isolated_process" if worker.isolated else "local_thread",
            "pc_sync_connected": False,
        }

    @router.get("/summary")
    def report_summary():
        repository = manager().repository
        return {
            "storage": report_storage(),
            "latest_completed": {
                kind: next(
                    iter(
                        repository.latest(
                            kind, 1, completed_only=True, primary_only=kind == "scan"
                        )
                    ),
                    None,
                )
                for kind in ("scan", "backtest")
            },
        }

    def detail(batch_id):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", batch_id):
            raise HTTPException(404, "Research batch not found")
        batch = manager().repository.get(batch_id)
        if batch is None:
            raise HTTPException(404, "Research batch not found")
        return batch

    @router.post("/batches/{batch_id}/retry-errors", status_code=202)
    def retry_scan_errors(batch_id: str):
        from services.scan_recheck import retry_request

        source = detail(batch_id)
        worker = manager()
        try:
            batch = worker.submit("scan", retry_request(worker.repository, source))
        except ResearchQueueFull as exc:
            raise HTTPException(429, str(exc), headers={"Retry-After": "10"}) from None
        except CloudWorkloadBusy as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {key: batch[key] for key in ("batch_id", "status", "requested_symbols")}

    @router.get("/batches/{batch_id}")
    def batch_detail(batch_id: str):
        # Persisted batches already contain JSON-native values. Avoid FastAPI's
        # recursive Python encoder for multi-megabyte campaign reports; render
        # the response in this sync endpoint's thread, keeping /livez responsive.
        return JSONResponse(detail(batch_id))

    @router.get("/batches/{batch_id}/workbench")
    def batch_workbench(batch_id: str, metadata_only: bool = False):
        batch = detail(batch_id)
        if not metadata_only and batch["kind"] == "scan":
            from services.scan_recheck import failed_symbols, latest_recheck

            batch["scan_recheck_available"] = bool(failed_symbols(batch))
            if batch["scan_recheck_available"]:
                batch["scan_recheck"] = latest_recheck(manager().repository, batch)
        if batch["report"]:
            if (
                batch["kind"] == "scan"
                and batch["report"].get("report_type") == "scanner_indicator_snapshot"
                and "entry_gate_summary" not in batch["report"]
            ):
                from services.scanner_workability import entry_gate_summary

                batch["report"]["entry_gate_summary"] = entry_gate_summary(
                    batch["report"].get("rows", []),
                    batch["strategy_id"],
                )
            excluded = {
                "csv",
                "xlsx_base64",
                "comparison_results",
                "allocations",
                "rejected_entries",
            }
            if metadata_only:
                excluded.update({"rows", "equity_curve", "benchmark"})
            elif (
                batch["kind"] == "backtest"
                and batch["report"].get("report_type")
                == "historical_backtest_exit_fills"
                and not batch["report"].get("equity_curve")
            ):
                technical = technical_getter()
                saved = (
                    technical.repository.by_run_id(batch["batch_id"])
                    if technical
                    else None
                )
                result = (saved or {}).get("result", {})
                batch["report"].update(
                    equity_curve=[
                        {"date": point["date"], "equity": point["equity"]}
                        for point in result.get("equity_curve", [])
                    ],
                    trade_interval=result.get("interval"),
                )
            batch["report"] = {
                key: value
                for key, value in batch["report"].items()
                if key not in excluded
            }
        return JSONResponse(batch)

    @router.get("/batches/{batch_id}/report.csv")
    def report_csv(batch_id: str):
        batch = detail(batch_id)
        if batch["status"] != "completed" or not batch["report"]:
            raise HTTPException(
                409, "Report is available only after the batch completes"
            )
        return Response(
            batch["report"]["csv"].encode("utf-8-sig"),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{batch_id}.csv"'},
        )

    @router.get("/batches/{batch_id}/consolidated.xlsx")
    def report_consolidated_excel(batch_id: str):
        from core.report_access import encrypted_excel
        from services.workbench_export import consolidated_workbook

        batch = detail(batch_id)
        report = batch.get("report") or {}
        if batch["kind"] != "backtest" or batch["status"] != "completed":
            raise HTTPException(
                409, "The backtest must complete before it can be exported"
            )
        accounts = [batch]
        if report.get("report_type") == "research_partition_manifest":
            accounts = [detail(row["batch_id"]) for row in report.get("rows", [])]
        if not accounts or any(
            account["kind"] != "backtest"
            or account["status"] != "completed"
            or (account.get("report") or {}).get("report_type")
            != "historical_backtest_exit_fills"
            for account in accounts
        ):
            raise HTTPException(
                409, "Completed trade evidence is unavailable for this run"
            )
        try:
            content = encrypted_excel(consolidated_workbook(batch, accounts))
        except ValueError:
            raise HTTPException(409, "Excel report is unavailable") from None
        filename = f"{batch_id}-consolidated.xlsx"
        return Response(
            content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.get("/batches/{batch_id}/report.xlsx")
    def report_excel(batch_id: str):
        from core.report_access import encrypted_excel

        batch = detail(batch_id)
        report = batch["report"]
        if (
            batch["status"] != "completed"
            or not report
            or not report.get("xlsx_base64")
        ):
            raise HTTPException(409, "Excel report is unavailable for this batch")
        try:
            content = encrypted_excel(
                base64.b64decode(report["xlsx_base64"], validate=True)
            )
        except ValueError:
            raise HTTPException(
                409,
                ("Configure the TrendForge export password before downloading Excel"),
            ) from None
        return Response(
            content,
            media_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            headers={"Content-Disposition": f'attachment; filename="{batch_id}.xlsx"'},
        )

    from api.scanner_workflow_router import scanner_workflow_router

    router.include_router(scanner_workflow_router(manager))
    return router
