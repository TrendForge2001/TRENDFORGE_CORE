"""Authenticated operator controls and strategy paper accounting."""

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from api.admin_auth import require_admin_api_key
from config.scanner_capacity import MAX_SCAN_SYMBOLS
from services.cloud_workload_gate import CloudWorkloadBusy
from services.paper_research_policy import ResearchStartBlocked
from services.strategy_paper_reporting import StrategyPaperReporting


class AutomationControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    admission_mode: Literal["validated", "research", "net_volume"] = "validated"
    universe: Literal["NIFTY 50", "NIFTY 100", "NIFTY 200", "NIFTY 500"] = "NIFTY 50"
    symbols: list[str] | None = Field(
        default=None, min_length=1, max_length=MAX_SCAN_SYMBOLS
    )
    strategy_ids: list[str] | None = Field(default=None, min_length=1, max_length=17)
    assume_short_borrow: StrictBool = False
    confirm_render_executor: StrictBool = False


class ManualPaperClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9._&-]{0,29}$")
    trade_id: StrictInt = Field(gt=0)


def paper_automation_router(
    *, automation_getter: Callable, paper_getter: Callable
) -> APIRouter:
    router = APIRouter(prefix="/paper", dependencies=[Depends(require_admin_api_key)])

    def automation():
        try:
            service = automation_getter()
        except Exception:
            service = None
        if service is None:
            raise HTTPException(503, "Saved-strategy paper automation is unavailable")
        return service

    @router.get("/automation")
    def automation_status() -> dict[str, Any]:
        try:
            return automation().status()
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "Paper automation status is unavailable") from None

    @router.put("/automation")
    def automation_control(request: AutomationControl) -> dict[str, Any]:
        try:
            return automation().configure(**request.model_dump(exclude_unset=True))
        except HTTPException:
            raise
        except (CloudWorkloadBusy, ResearchStartBlocked) as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError:
            raise HTTPException(
                422,
                "Choose four-hour Net Volume with the full NIFTY 50 long-only paper scope.",
            ) from None
        except Exception:
            raise HTTPException(
                503, "Paper automation settings could not be saved"
            ) from None

    @router.post("/positions/close")
    def manual_close(request: ManualPaperClose):
        from services.paper_manual_exit import PaperPositionChanged, close_position

        try:
            owner = automation()
            return close_position(
                paper_getter(),
                owner.quotes,
                symbol=request.symbol,
                trade_id=request.trade_id,
                now=owner._now(),
            )
        except HTTPException:
            raise
        except PaperPositionChanged as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception:
            raise HTTPException(
                503,
                "Paper exit could not be recorded. A fresh market quote is required; "
                "refresh and retry.",
            ) from None

    @router.get("/trade-reports")
    def trade_reports(
        period: Literal["daily", "weekly", "monthly", "yearly", "all"] = "all",
    ) -> dict[str, Any]:
        from services.paper_trade_reports import PaperTradeReports

        try:
            paper = paper_getter()
            if paper is None:
                raise ValueError("Unavailable")
            return PaperTradeReports(paper).statement(period=period)
        except Exception:
            raise HTTPException(503, "Paper trade report is unavailable") from None

    @router.get("/trade-reports.xlsx")
    def trade_report_export(
        period: Literal["daily", "weekly", "monthly", "yearly", "all"] = "all",
    ):
        from core.report_access import encrypted_excel
        from webapp.paper_trade_reports import workbook

        result = encrypted_excel(workbook(trade_reports(period)))
        return Response(
            result,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Cache-Control": "private, no-store"},
        )

    @router.get("/strategy-pnl")
    def strategy_pnl(
        period: Literal["daily", "weekly", "monthly", "yearly", "all"] = "daily",
    ) -> dict[str, Any]:
        try:
            paper = paper_getter()
            if paper is None:
                raise ValueError("Unavailable")
            return StrategyPaperReporting(paper).statement(period=period)
        except Exception:
            raise HTTPException(503, "Strategy paper P&L is unavailable") from None

    return router
