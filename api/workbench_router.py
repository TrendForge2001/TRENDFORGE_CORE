"""Read-only market evidence and strategy catalog for the private workbench."""

from datetime import date, datetime
from functools import lru_cache
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from api.admin_auth import require_admin_api_key
from config.stock_lists import EQUITY_STOCK_LISTS, stock_list_label
from scanner.approved_strategies import active, exit_only
from scanner.portfolio_policy import number
from scanner.strategy_horizons import HORIZONS, horizon_strategies
from scanner.strategy_registry import (
    REGISTRY_VERSION,
    SCANNER_CHOICE_IDS,
    list_strategies,
)


@lru_cache(maxsize=1)
def _stock_list_catalog():
    from providers.nse_broad_market_constituents import (
        NSEBroadMarketConstituentProvider,
    )
    from providers.stock_list_catalog import StockListCatalogProvider

    return StockListCatalogProvider(NSEBroadMarketConstituentProvider())


def workbench_router(technical_getter, *, quote_getter=None):
    router = APIRouter(
        prefix="/workbench", dependencies=[Depends(require_admin_api_key)]
    )

    @router.get("/catalog")
    def catalog():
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
                and (active(key) or status == "staged_paper_execution")
                else "RESEARCH"
            )
            horizons = choices.get(key, [])
            from scanner.netvol_ema_rsi_pivot import STRATEGY_ID as NETVOL_ID

            backtest_horizons = (
                []
                if key == NETVOL_ID
                else [
                    horizon
                    for horizon in horizons
                    if not active(key)
                    or not exit_only(
                        key, "intraday" if horizon == "intraday" else "swing"
                    )
                ]
            )
            rows.append(
                {
                    **definition,
                    "lifecycle": lifecycle,
                    "horizons": horizons,
                    "backtest_horizons": backtest_horizons,
                    "scanner": key in SCANNER_CHOICE_IDS,
                    "policy_overrides": active(key),
                }
            )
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

    @router.post("/streak-scan/{scanner_id}")
    def streak_scan(scanner_id: str):
        from scanner.streak_rules import catalog as streak_catalog
        from services.streak_scans import SCAN_LOCK, run_scan

        definition = streak_catalog().get(scanner_id)
        if definition is None:
            raise HTTPException(404, "Unknown Streak scanner")
        if not SCAN_LOCK.acquire(blocking=False):
            raise HTTPException(409, "A Streak scan is already running")
        try:
            members = _stock_list_catalog().load("NIFTY 50")
            symbols = list(dict.fromkeys(row["symbol"] for row in members["members"]))
            if len(symbols) != 50:
                raise HTTPException(
                    503, "A complete Nifty 50 membership list is unavailable"
                )
            return run_scan(definition, symbols, technical_getter())
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                503, "Streak scan unavailable. Check Kite and market-data health."
            ) from None
        finally:
            SCAN_LOCK.release()

    @router.get("/ema-pivot-basket")
    def basket_scope():
        from services.basket_paper_plan import VERSION as basket_version
        from services.ema_pivot_basket import BATCH_SIZE, UNIVERSE, snapshot
        from services.streak_scans import IST, _expected_bar

        try:
            names, revision, stale = snapshot(_stock_list_catalog())
        except Exception:
            return JSONResponse(
                {"detail": "Nifty Total Market membership is unavailable from NSE."},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return {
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

    @router.post("/ema-pivot-basket")
    def basket_batch(
        revision: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
        candle_at: date,
        offset: Annotated[int, Query(ge=0)],
        run_id: Annotated[str | None, Query(pattern=r"^[a-f0-9-]{36}$")] = None,
        send_to_paper: bool = False,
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
            saved = saved_basket(database) if database is not None else {}
            stored = next(
                (
                    item
                    for item in (saved.get("active"), saved.get("completed"))
                    if item and item["id"] == run_id
                ),
                None,
            )
            from services.basket_paper_plan import VERSION as basket_version

            if (
                stored
                and stored["scope"].get("basket_policy_version") != basket_version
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
                )
            rows = [{**row, "name": names[row["symbol"]]} for row in rows]
            if run_id and database is not None:
                save_batch(
                    database,
                    saved,
                    run_id,
                    {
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

    @router.get("/benchmark")
    def benchmark(start: date | None = None, end: date | None = None):
        return {"candles": history("NIFTY 50", "1d", start, end)}

    return router
