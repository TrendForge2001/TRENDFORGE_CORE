"""Fetch and export four-hour volume backtests through the research queue."""

from datetime import datetime

import pandas as pd

from backtest.four_hour_volume_engine import FourHourVolumeBacktestEngine, prepare
from backtest.history_alignment import align_history
from services.research_capacity import ResearchCapacityExceeded
from services.research_report import build_report
from services.streak_scans import IST, _bars


def run(technical, batch_id, request, progress):
    now = datetime.now(IST)
    cutoff = pd.Timestamp(now).normalize() - pd.Timedelta(days=30)
    settings = request["settings"]
    symbols = request["symbols"]
    frames, excluded, observed = {}, [], 0
    for offset in range(0, len(symbols), 5):
        chunk = symbols[offset : offset + 5]
        candles, _ = technical.market_data.batch_candles_with_errors(
            chunk, period="85d", interval="15m"
        )
        daily, _ = technical.market_data.batch_candles_with_errors(
            chunk, period="150d", interval="1d"
        )
        for symbol in chunk:
            try:
                intraday = _bars(technical, candles[symbol], "15m", now)
                reference = _bars(technical, daily[symbol], "1d", now)
                observed += len(intraday) + len(reference)
                if observed > request.get("max_candle_rows", float("inf")):
                    raise ResearchCapacityExceeded(
                        "Four-hour backtest exceeded its candle budget"
                    )
                frame = prepare(intraday, reference, now=now, cutoff=cutoff)
                if len(frame) < 2:
                    raise ValueError("Insufficient execution candles")
                frames[symbol] = frame
            except (KeyError, TypeError, ValueError):
                excluded.append(
                    {"symbol": symbol, "reason": "insufficient_completed_history"}
                )
        progress("history", min(offset + len(chunk), len(symbols)))
    aligned, alignment = align_history(frames, preserve_window=True)
    alignment["excluded_symbols"].extend(excluded)
    engine = FourHourVolumeBacktestEngine()
    result = engine.run(
        aligned,
        strategy_id=settings["strategy_id"],
        mode="swing",
        interval="15m",
        cost_bps=request.get("cost_bps", 12),
        slippage_bps=request.get("slippage_bps", 5),
        max_positions=2,
        risk_fraction=0.01,
        max_position_fraction=0.5,
        progress=lambda done, total: progress("simulation", done, total),
    )
    result.update(
        run_id=batch_id,
        status="completed",
        strategy_id=settings["strategy_id"],
        mode="swing",
        period="30d",
        interval="15m",
        engine={"name": "FourHourVolumeBacktestEngine", "version": engine.VERSION},
        history_alignment=alignment,
        parameters={
            "strategy_version": engine.VERSION,
            "deployment_limit": 100000,
            "cash_reserve": 0,
            "max_positions": 2,
            "risk_fraction": 0.01,
            "entry_fill": "13:15 IST observed open plus slippage",
            "same_bar_priority": "stop_before_target",
        },
    )
    return build_report(
        result,
        kind="backtest",
        horizon=request["horizon"],
        stock_list=request["stock_list"],
        historical=True,
    )
