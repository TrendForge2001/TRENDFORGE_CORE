"""Synthetic acceptance fixture: real job persistence, zero broker construction."""

import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import numpy as np
import pandas as pd

from api import workbench_router as routes
from api.paper_automation_router import paper_automation_router
from core.workbench_web import workbench_routes
from providers.kite_paper_quotes import FreshKitePaperQuotes
from services import basket_paper_plan
from services import ema_pivot_basket as basket
from tests.support import paper_browser_app as base

base.state["enabled"] = True
base.auto.max_capital_per_trade_percent = 50.0
members = [
    {"symbol": name, "name": name}
    for name in ["BRITANNIA", "SUNFLAG", *[f"TEST{i:03d}" for i in range(498)]]
]
routes._stock_list_catalog = lambda: SimpleNamespace(
    load=lambda _: {"members": members}
)


def candles(*args, **kwargs):
    index = pd.bdate_range(end="2026-12-09", periods=240, tz="Asia/Kolkata")
    values = np.linspace(90, 110, len(index))
    return pd.DataFrame(
        {
            "open": values - 0.3,
            "high": values + 0.6,
            "low": values - 0.7,
            "close": values,
            "volume": 1000,
        },
        index=index,
    )


def scan(symbols, *args, **kwargs):
    time.sleep(0.08)
    rows = [
        {
            "symbol": name,
            "status": "candidate"
            if name in {"BRITANNIA", "SUNFLAG"}
            else "ema_filtered",
            "entry": 100 if name in {"BRITANNIA", "SUNFLAG"} else None,
            "signal_close": 100,
            "ema20": 99.5,
            "ema50": 99.4,
            "rsi": 55,
            "volume": 1300,
            "volume_ma20": 1000,
            "volume_multiple": 1.3,
            "rsi_passed": True,
            "volume_passed": True,
            "exit": 110,
            "final_exit": 120,
            "stop_reference": 97.95,
            "target_name": "R1",
            "final_target_name": "R2",
            "first_target_r": 2,
            "signal_evidence": {
                "row": dict(
                    close=100,
                    open=98,
                    low=97,
                    volume=160,
                    EMA_20=98,
                    EMA_50=96,
                    RSI_WILDER_14=60,
                    RSI_SMA_5=57,
                    VOL_SMA_20_PREV=100,
                    NET_VOLUME=160,
                    NET_VOLUME_SUM_5=210,
                    FIB_MONTH_S1=99,
                    FIB_MONTH_S2=98,
                    FIB_MONTH_S3=97,
                    FIB_MONTH_P=105,
                    FIB_MONTH_R1=110,
                    FIB_MONTH_R2=120,
                    FIB_MONTH_R3=130,
                ),
                "previous": {"close": 97, "RSI_WILDER_14": 58},
            },
            "reason": None
            if name in {"BRITANNIA", "SUNFLAG"}
            else "Close must be within 1% of both EMAs",
        }
        for name in symbols
    ]

    strategy_id = kwargs.get("strategy_id", "tf_netvol_ema_rsi_pivot")
    for row in rows:
        row["strategy_id"] = strategy_id
        row["signal_evidence"]["strategy_id"] = strategy_id
        if strategy_id == "tf_netvol_long_term":
            row["ema100"] = 99.3
            evidence = row["signal_evidence"]["row"]
            evidence["EMA_100"] = evidence["EMA_50"]
            evidence["EMA_50"] = evidence.pop("EMA_20")
            for key in list(evidence):
                if key.startswith("FIB_MONTH_"):
                    evidence[key.replace("FIB_MONTH_", "FIB_YEAR_")] = evidence.pop(key)
        from indicators.fibonacci_extensions import extend_levels

        prefix = "FIB_YEAR_" if strategy_id == "tf_netvol_long_term" else "FIB_MONTH_"
        levels = {
            key.removeprefix(prefix): value
            for key, value in row["signal_evidence"]["row"].items()
            if key.startswith(prefix)
        }
        row["pivot_extensions"] = {
            key: value
            for key, value in extend_levels(levels).items()
            if key in {"R4", "R5", "R6", "S4", "S5", "S6"}
        }
    return rows


basket.scan_batch = scan
synthetic_plan = basket_paper_plan.plan_at_fill(
    {
        "policy_version": basket_paper_plan.VERSION,
        "signal_evidence": scan(["BRITANNIA"])[0]["signal_evidence"],
    },
    100,
)
base.paper.runtime.open(
    SimpleNamespace(
        symbol="NETVOL",
        side="BUY",
        quantity=2,
        price=100,
        stoploss=synthetic_plan["stoploss"],
        target2=synthetic_plan["target2"],
        trade_mode="swing",
        strategy_id=basket_paper_plan.ACTIVE_STRATEGY_ID,
        strategy_name="Net Volume",
        paper_plan=synthetic_plan,
    ),
    now=base.NOW,
)


manual_owner = SimpleNamespace(
    quotes=FreshKitePaperQuotes(
        SimpleNamespace(
            quote=lambda symbols: {
                symbol: {"last_price": 101, "timestamp": base.NOW} for symbol in symbols
            }
        )
    ),
    _now=lambda: base.NOW,
)
base.core.include_router(
    paper_automation_router(
        automation_getter=lambda: manual_owner, paper_getter=lambda: base.paper
    )
)


technical = SimpleNamespace(
    repository=SimpleNamespace(db=base.database),
    market_data=SimpleNamespace(candles=candles),
    _completed_bars=lambda frame, **kwargs: frame,
    _as_ist=lambda stamp: stamp,
)
router = routes.workbench_router(
    lambda: technical,
    paper_auto_getter=lambda: base.auto,
    quote_getter=lambda: SimpleNamespace(health=lambda: {"authenticated": True}),
)
base.core.include_router(router)
original = base.app.router.lifespan_context


@asynccontextmanager
async def lifespan(app):
    async with original(app):
        await router.basket_worker.start()
        try:
            yield
        finally:
            await router.basket_worker.stop()


base.app.router.lifespan_context = lifespan


@base.core.get("/workspace/kite-trading-readiness")
def kite_readiness():
    return {"authenticated": True, "broker_orders_allowed": False}


classic = next(
    route.app
    for route in base.app.routes
    if getattr(route, "name", None) == "trendforge-ui"
)
mounted, assets = workbench_routes(base.core, classic)
base.app.router.routes[0:0] = mounted
app = base.app
