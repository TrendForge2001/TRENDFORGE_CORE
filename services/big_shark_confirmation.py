"""Read-only daily confirmation, separate from the institutional activity rule."""

from datetime import UTC, datetime

import pandas as pd

from scanner import netvol_ema_rsi_pivot as netvol
from services.big_shark_activity import activity_view
from services.technical_trading_service import TechnicalTradingService

RULE = "big-shark-net-volume-confirmation-v2"


def evaluate_daily(frame, *, now):
    daily = netvol.prepare(frame, weekly=False, now=now)
    result = netvol.signal(daily, weekly=False, tick=0.05)
    current = daily.iloc[-1]
    stamp = pd.Timestamp(daily.index[-1])
    common = {
        "rule": RULE,
        "strategy_id": netvol.STRATEGY_ID,
        "bar_closed_at": (
            stamp.normalize() + pd.Timedelta(hours=15, minutes=30)
        ).isoformat(),
        "checked_at": now.astimezone(UTC).isoformat(),
        "indicators": result["indicators"],
    }
    if not result["evidence"]["native_indicator_warmup"]:
        return {
            **common,
            "price_signal": "NO_DATA",
            "reason": "Insufficient Net Volume indicators or previous-year coverage",
        }
    if TechnicalTradingService._execution_block_reason(daily, mode="swing", now=now):
        return {
            **common,
            "price_signal": "STALE_DATA",
            "reason": "Latest completed daily session is missing",
        }
    return {
        **common,
        "price_signal": "SELL_EXIT" if result["signal"] == "EXIT" else result["signal"],
        "buy_checks": result["evidence"],
        "sell_checks": {"heavy_selling_below_ema20": netvol.distribution_exit(current)},
        "entry_plan": result.get("entry_plan"),
        "crossed_resistance": [],
        "crossed_support": [],
    }


def refresh_confirmations(
    snapshot, market_data, symbols, *, now=None, horizon="short_term"
):
    now = now or datetime.now(UTC)
    from services.institutional_stock_rating import HORIZONS, technical_evidence

    if horizon not in HORIZONS:
        raise ValueError("Choose Short Term or Long Term for stock ratings")
    result = activity_view(snapshot, now=now)
    rows = {r["symbol"]: r for r in result["signals"] if r.get("symbol")}
    if not symbols or len(symbols) > 5 or len(set(symbols)) != len(symbols):
        raise ValueError("Choose between one and five distinct mapped stocks.")
    if any(symbol not in rows for symbol in symbols):
        raise ValueError(
            "Technical checks require symbols from this private activity snapshot."
        )
    for symbol in symbols:
        row = rows[symbol]
        try:
            raw = market_data.candles(symbol, period="5y", interval="1d")
            evidence = evaluate_daily(raw, now=now)
            rating_technical = technical_evidence(raw, horizon=horizon, now=now)
        except Exception:
            # Provider error text may contain credentials and must stay private.
            evidence = {
                "rule": RULE,
                "price_signal": "NO_DATA",
                "reason": "Completed daily candles are unavailable or invalid",
                "checked_at": now.astimezone(UTC).isoformat(),
            }
            rating_technical = {
                "status": "NO_DATA",
                "reason": "Completed daily candles are unavailable",
            }
        price_signal = evidence["price_signal"]
        activity = row["activity_signal"]
        confirmation = (
            price_signal if price_signal in {"NO_DATA", "STALE_DATA"} else "WAIT"
        )
        if activity == "NO_DATA":
            confirmation = "NO_ACTIVITY_DATA"
        elif price_signal == "BUY" and activity == "BUY":
            confirmation = "BUY_CONFIRMED"
        elif price_signal == "SELL_EXIT" and activity == "SELL":
            confirmation = "SELL_EXIT_CONFIRMED"
        row["technical_confirmation"] = confirmation
        row["technical_evidence"] = evidence
        row["technical_checked_at"] = now.astimezone(UTC).isoformat()
        row.setdefault("rating_technicals", {})[horizon] = rating_technical
    result["execution_enabled"] = False
    return result
