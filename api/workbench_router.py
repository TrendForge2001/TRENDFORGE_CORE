"""Read-only market evidence and strategy catalog for the private workbench."""

from datetime import date, datetime
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool

from api.admin_auth import require_admin_api_key
from config.stock_lists import EQUITY_STOCK_LISTS, stock_list_label
from scanner import positional_core, positional_paper
from scanner.approved_strategies import active
from scanner.portfolio_policy import number
from scanner.strategy_horizons import HORIZONS, horizon_strategies
from scanner.strategy_registry import (
    REGISTRY_VERSION,
    SCANNER_CHOICE_IDS,
    list_strategies,
)


class BasketJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    send_to_paper: StrictBool = False
    strategy_id: Literal[
        "tf_netvol_ema_rsi_pivot",
        "tf_netvol_long_term",
        "tf_medium_ema50_100",
        "tf_long_ema100_200",
        "tf_daily_vwma20_50_rsi_fibonacci_yearly",
        "tf_adx_trend_pullback",
        "tf_macd_momentum_turn",
        "tf_donchian_breakout",
        "tf_pivot_reversal",
        "all",
    ] = "tf_netvol_ema_rsi_pivot"


class BasketJobControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    action: Literal["pause", "resume"]


@lru_cache(maxsize=1)
def _stock_list_catalog():
    from providers.stock_list_catalog import operational_catalog

    return operational_catalog()


def workbench_router(technical_getter, *, quote_getter=None, paper_auto_getter=None):
    router = APIRouter(
        prefix="/workbench", dependencies=[Depends(require_admin_api_key)]
    )

    @router.get("/connection")
    def connection_health():
        try:
            health = quote_getter().health() if quote_getter else None
            if not isinstance(health, dict):
                raise ValueError("Missing health evidence")
            return {"authenticated": health.get("authenticated") is True}
        except Exception:
            raise HTTPException(503, "Connection health is unavailable") from None

    @router.get("/session")
    def market_session():
        from datetime import time, timedelta

        from services.trading_calendar import is_market_day

        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        trading = is_market_day(now)
        entry_open = trading and time(9, 30) <= now.time() < time(14, 45)
        market_open = trading and time(9, 15) <= now.time() < time(15, 30)
        next_entry = None
        for offset in range(15):
            candidate = (now + timedelta(days=offset)).replace(
                hour=9, minute=30, second=0, microsecond=0
            )
            if candidate > now and is_market_day(candidate):
                next_entry = candidate.isoformat()
                break
        return {
            "checked_at": now.isoformat(),
            "market_open": market_open,
            "entry_window_open": entry_open,
            "next_entry_at": next_entry,
            "entry_hours": "09:30–14:45 IST",
            "market_hours": "09:15–15:30 IST",
        }

    @router.get("/catalog")
    def catalog():
        from scanner.four_hour_volume import VOLUME_STRATEGIES
        from services.stock_report_service import DEFAULTS

        choices = {}
        for horizon in HORIZONS:
            for definition in horizon_strategies(horizon).values():
                key = definition["strategy_id"]
                choices.setdefault(key, []).append(horizon)
        rows = []
        for definition in list_strategies():
            key = definition["strategy_id"]
            status = definition["implementation_status"]
            lifecycle = (
                "PRODUCTION"
                if status == "production"
                else "PAPER"
                if definition["paper_eligible"]
                and (
                    active(key)
                    or status
                    in {
                        "staged_paper_execution",
                        "dedicated_paper",
                        "owner_enabled_paper",
                    }
                )
                else "RESEARCH"
            )
            horizons = choices.get(key, [])
            backtest_horizons = []
            rows.append(
                {
                    **definition,
                    "lifecycle": lifecycle,
                    "horizons": horizons,
                    "backtest_horizons": backtest_horizons,
                    "scanner": key in SCANNER_CHOICE_IDS,
                    "policy_overrides": active(key)
                    or positional_core.weekly_yearly(key)
                    or positional_core.research_key(key),
                    "execution_profile": (
                        positional_paper.PROFILES.get(key)
                        if positional_paper.enabled()
                        else None
                    ),
                }
            )
        rows.extend({
            "strategy_id": key, "name": f"{multiple}× Four-hour Net Volume Breakout",
            "description": "Bullish volume breakout or pivot reversal on the completed NSE opening block.",
            "direction": "LONG", "modes": ["swing"], "lifecycle": "RESEARCH",
            "horizons": ["short_term"], "backtest_horizons": ["short_term"],
            "scanner": False, "policy_overrides": False,
            "entry_rules": [f"Volume at least {multiple}× the prior 20 opening blocks; enter at the next candle open."],
            "exit_rules": ["One tick below the entry pivot or the first qualifying pivot 5–10% above the fill."],
        } for key, multiple in VOLUME_STRATEGIES.items())
        return {
            "version": REGISTRY_VERSION,
            "strategies": rows,
            "stock_lists": [
                {"name": name, "label": stock_list_label(name)}
                for name in EQUITY_STOCK_LISTS
            ],
            "stock_report_defaults": DEFAULTS,
        }

    def history(symbol, interval, start, end):
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if (
            (start and end and start > end)
            or (start and start > today)
            or (end and end > today)
        ):
            raise HTTPException(422, "Choose a valid historical candle window")
        warmup = 390 if interval == "1d" else 22
        days = (today - (start or end or today)).days + warmup
        if days > 2250:
            raise HTTPException(
                422, "The requested candle window is outside supported history"
            )
        try:
            technical = technical_getter()
            frame = technical.market_data.candles(
                symbol, period=f"{days}d", interval=interval
            )
            frame = technical._completed_bars(frame, interval=interval)
        except Exception:
            raise HTTPException(
                503, "Completed market candles are temporarily unavailable"
            ) from None
        candles = []
        for stamp, row in frame.iterrows():
            stamp = technical._as_ist(stamp)
            if stamp is None or (end and stamp.date() > end):
                continue
            values = {
                key: number(row.get(key))
                for key in ("open", "high", "low", "close", "volume")
            }
            if all(values[key] is not None for key in ("open", "high", "low", "close")):
                candles.append({"date": stamp.isoformat(), **values})
        return candles

    @router.get("/candles/{symbol}")
    def candles(
        symbol: str,
        interval: str = Query(default="1d", pattern=r"^(1d|15m)$"),
        start: date | None = None,
        end: date | None = None,
    ):
        import re

        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._&-]{0,29}", symbol) or ".." in symbol:
            raise HTTPException(422, "Invalid NSE symbol")
        return {"candles": history(symbol, interval, start, end)}

    from services.volume_breakout_scan import VolumeScanJob

    def streak_symbols(universe="NIFTY 50"):
        members = _stock_list_catalog().load(universe)
        symbols = list(dict.fromkeys(row["symbol"] for row in members["members"]))
        if len(symbols) != (50 if universe == "NIFTY 50" else 750) or len(
            symbols
        ) != len(members["members"]):
            raise ValueError(f"Complete {universe} membership is unavailable")
        return symbols

    volume_jobs = {
        universe: VolumeScanJob(
            technical_getter, lambda universe=universe: streak_symbols(universe)
        )
        for universe in ("NIFTY 50", "NIFTY TOTAL MARKET")
    }

    @router.get("/streak-scan/{scanner_id}")
    def streak_scan_status(
        scanner_id: str,
        universe: Literal["NIFTY 50", "NIFTY TOTAL MARKET"] = "NIFTY 50",
    ):
        from scanner.streak_rules import catalog as streak_catalog

        definition = streak_catalog().get(scanner_id)
        if not definition or "volumeMultiple" not in definition:
            raise HTTPException(404, "Unknown volume scanner")
        return volume_jobs[universe].status(definition)

    @router.post("/streak-scan/{scanner_id}")
    def streak_scan(
        scanner_id: str,
        universe: Literal["NIFTY 50", "NIFTY TOTAL MARKET"] = "NIFTY 50",
    ):
        from scanner.streak_rules import catalog as streak_catalog
        from services.streak_scans import SCAN_LOCK, run_scan

        definition = streak_catalog().get(scanner_id)
        if definition is None:
            raise HTTPException(404, "Unknown Streak scanner")
        if "volumeMultiple" in definition:
            return volume_jobs[universe].start(definition)
        if not SCAN_LOCK.acquire(blocking=False):
            raise HTTPException(409, "A Streak scan is already running")
        try:
            return run_scan(definition, streak_symbols(), technical_getter())
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                503, "Streak scan unavailable. Check Kite and market-data health."
            ) from None
        finally:
            SCAN_LOCK.release()

    @router.get("/ema-pivot-basket")
    def basket_scope(
        strategy_id: Literal[
            "tf_netvol_ema_rsi_pivot",
            "tf_netvol_long_term",
            "tf_medium_ema50_100",
            "tf_long_ema100_200",
            "tf_daily_vwma20_50_rsi_fibonacci_yearly",
            "tf_adx_trend_pullback",
            "tf_macd_momentum_turn",
            "tf_donchian_breakout",
            "tf_pivot_reversal",
            "all",
        ] = "tf_netvol_ema_rsi_pivot",
    ):
        from services.basket_paper_plan import scope_version

        basket_version = scope_version()
        from scanner import positional_paper

        if positional_paper.enabled() and strategy_id not in positional_paper.IDS | {
            "all"
        }:
            raise HTTPException(422, "This strategy is frozen for new basket scans")
        from services.ema_pivot_basket import BATCH_SIZE, UNIVERSE, snapshot
        from services.streak_scans import IST, _expected_bar

        try:
            names, revision, stale = snapshot(_stock_list_catalog())
        except Exception:
            return JSONResponse(
                {"detail": "NIFTY 500 membership is unavailable from NSE."},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return {
            "strategy_id": strategy_id,
            "execution_profiles": positional_paper.PROFILES
            if positional_paper.enabled()
            else None,
            "universe": UNIVERSE,
            "count": len(names),
            "revision": revision,
            "stale_membership": stale,
            "basket_policy_version": basket_version,
            "page_size": BATCH_SIZE,
            "candle_at": _expected_bar(datetime.now(IST), "1d").date().isoformat(),
        }

    @router.get("/ema-pivot-basket/saved")
    def read_basket():
        from services.ema_pivot_basket import saved_basket

        return saved_basket(technical_getter().repository.db)

    @router.get("/ema-pivot-basket/preview/{symbol}")
    def basket_trade_preview(symbol: str):
        from services.basket_trade_preview import preview
        from services.ema_pivot_basket import saved_basket
        from services.paper_admission_policy import capture

        if paper_auto_getter is None:
            raise HTTPException(503, "Paper account settings are unavailable")
        saved = saved_basket(technical_getter().repository.db)
        run = saved.get("active") or saved.get("completed") or {}
        row = next(
            (item for item in run.get("rows", []) if item.get("symbol") == symbol), None
        )
        if row is None:
            raise HTTPException(404, "Stock not found in the current saved scan")
        try:
            return preview(row, capture(paper_auto_getter()))
        except (ValueError, KeyError, TypeError):
            raise HTTPException(
                409,
                "A current qualifying setup and valid account settings are required",
            ) from None

    @router.post("/ema-pivot-basket")
    def basket_batch(
        revision: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
        candle_at: date,
        offset: Annotated[int, Query(ge=0)],
        run_id: Annotated[str | None, Query(pattern=r"^[a-f0-9-]{36}$")] = None,
        send_to_paper: bool = False,
        strategy_id: Literal[
            "tf_netvol_ema_rsi_pivot",
            "tf_netvol_long_term",
            "tf_medium_ema50_100",
            "tf_long_ema100_200",
            "tf_daily_vwma20_50_rsi_fibonacci_yearly",
            "tf_adx_trend_pullback",
            "tf_macd_momentum_turn",
            "tf_donchian_breakout",
            "tf_pivot_reversal",
            "all",
        ] = "tf_netvol_ema_rsi_pivot",
    ):
        from services.basket_paper_handoff import enabled as basket_paper_enabled
        from services.streak_scans import IST, SCAN_LOCK

        paper_requested_at = datetime.now(IST).isoformat() if send_to_paper else None
        if send_to_paper and (
            run_id is None or offset != 0 or not basket_paper_enabled()
        ):
            raise HTTPException(
                409,
                "Paper handoff must be authorized at the start of a new basket scan.",
            )
        from providers.kite_scan_pacing import paced_kite_scan
        from services.ema_pivot_basket import (
            BATCH_SIZE,
            UNIVERSE,
            save_batch,
            saved_basket,
            scan_batch,
            snapshot,
        )

        if not SCAN_LOCK.acquire(blocking=False):
            raise HTTPException(409, "Another Streak scan is running. Retry this scan.")
        try:
            names, current, stale = snapshot(_stock_list_catalog())
            if offset >= len(names):
                raise HTTPException(422, "Scan offset exceeds current membership")
            if revision != current:
                raise HTTPException(
                    409, "Nifty membership changed. Restart the basket scan."
                )
            technical = technical_getter()
            database = technical.repository.db if run_id else None
            if (
                database is not None
                and background_worker.owns_scan()
                and not background_worker.inside_batch
            ):
                raise HTTPException(
                    409,
                    "A background job owns scan progress. "
                    "Manage it from Strategy Basket.",
                )
            saved = saved_basket(database) if database is not None else {}
            stored = next(
                (
                    item
                    for item in (saved.get("active"), saved.get("completed"))
                    if item and item["id"] == run_id
                ),
                None,
            )
            from services.basket_paper_plan import scope_version

            basket_version = scope_version()
            from scanner import positional_paper

            if (
                positional_paper.enabled()
                and strategy_id not in positional_paper.IDS | {"all"}
            ):
                raise HTTPException(422, "This strategy is frozen for new basket scans")

            if stored and (
                stored["scope"].get("basket_policy_version") != basket_version
                or stored["scope"].get("strategy_id", "tf_netvol_ema_rsi_pivot")
                != strategy_id
            ):
                raise HTTPException(409, "Basket rules changed. Start a fresh scan.")
            if stored and len(stored["rows"]) > offset:
                return {"rows": stored["rows"][offset : offset + BATCH_SIZE]}
            if offset and run_id and (not stored or len(stored["rows"]) != offset):
                raise HTTPException(
                    409, "Saved basket progress changed. Reload the basket."
                )
            with paced_kite_scan():
                rows = scan_batch(
                    sorted(names)[offset : offset + BATCH_SIZE],
                    technical,
                    quote_getter,
                    candle_at=candle_at.isoformat(),
                    strategy_id=strategy_id,
                )
            rows = [{**row, "name": names[row["symbol"]]} for row in rows]
            if run_id and database is not None:
                save_batch(
                    database,
                    saved,
                    run_id,
                    {
                        "strategy_id": strategy_id,
                        "universe": UNIVERSE,
                        "count": len(names),
                        "revision": revision,
                        "stale_membership": stale,
                        "page_size": BATCH_SIZE,
                        "candle_at": candle_at.isoformat(),
                        "paper_requested_at": paper_requested_at,
                        "basket_policy_version": basket_version,
                    },
                    offset,
                    rows,
                )
            return {"rows": rows}
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception:
            raise HTTPException(
                503,
                "Kite history unavailable for this batch. "
                "Check authentication and retry.",
            ) from None
        finally:
            SCAN_LOCK.release()

    from services.basket_scan_worker import BasketScanWorker

    background_worker = BasketScanWorker(
        lambda: technical_getter().repository.db, basket_scope, basket_batch
    )
    router.basket_worker = background_worker

    @router.get("/ema-pivot-basket/jobs")
    def basket_jobs(run_id: UUID | None = None):
        return background_worker.status(run_id)

    @router.post("/ema-pivot-basket/jobs")
    def queue_basket(request: BasketJobRequest):
        from services.basket_paper_handoff import enabled

        if request.send_to_paper and not enabled():
            raise HTTPException(409, "Strategy Basket paper handoff is disabled")
        try:
            return background_worker.queue(
                request.request_id, request.send_to_paper, request.strategy_id
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post("/ema-pivot-basket/jobs/control")
    def control_basket(request: BasketJobControl):
        try:
            return background_worker.control(request.run_id, request.action)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @router.get("/benchmark")
    def benchmark(start: date | None = None, end: date | None = None):
        return {"candles": history("NIFTY 50", "1d", start, end)}

    return router
