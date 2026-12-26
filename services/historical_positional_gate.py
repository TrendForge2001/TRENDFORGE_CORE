"""Point-in-time entry gate using only the preceding completed index session."""

import pandas as pd

from indicators.approved_strategies import add_native
from scanner.portfolio_policy import number
from scanner.weekly_floor import daily_history, local_now
from services.trading_calendar import latest_completed_session

VERSION = "nifty50-completed-ema50-rsi48-v1"


class HistoricalRegimeGate:
    def __init__(self, frame):
        self.rows = {stamp.date(): row for stamp, row in frame.iterrows()}
        self.cache = {}

    def __call__(self, stamp):
        opening = local_now(stamp).normalize() + pd.Timedelta(hours=9, minutes=15)
        day = opening.date()
        if day in self.cache:
            return self.cache[day]
        expected = latest_completed_session(opening)
        row = self.rows.get(expected)
        values = [
            number(row.get(key)) if row is not None else None
            for key in ("close", "EMA_50", "RSI_WILDER_14")
        ]
        close, ema, rsi = values
        reason = (
            "regime_index_session_missing_or_unwarmed"
            if None in values or min(close, ema) <= 0
            else "regime_nifty50_below_ema50"
            if close < ema
            else "regime_nifty50_rsi_below_48"
            if rsi < 48
            else None
        )
        self.cache[day] = reason
        return reason


def load_gate(market, *, first, now):
    observed = local_now(now)
    days = max(420, (observed.normalize() - local_now(first).normalize()).days + 420)
    try:
        raw = market.candles("NIFTY 50", period=f"{days}d", interval="1d")
        frame = add_native(daily_history(raw, now=observed))
        frame["EMA_50"] = frame.close.ewm(span=50, adjust=False, min_periods=50).mean()
        valid = frame[["close", "EMA_50", "RSI_WILDER_14"]].dropna()
        if valid.empty:
            raise ValueError
    except Exception:
        raise ValueError(
            "NIFTY 50 regime history is unavailable; backtest blocked"
        ) from None
    gate = HistoricalRegimeGate(frame)
    metadata = {
        "version": VERSION,
        "index": "NIFTY 50",
        "rule": "prior_completed_close >= daily_EMA50 and RSI14 >= 48",
        "entry_check": "next_observed_session_open_before_sizing",
        "same_day_index_close_used": False,
        "missing_index_session": "reject_entry_no_forward_fill",
        "first_index_session": frame.index[0].date().isoformat(),
        "last_index_session": frame.index[-1].date().isoformat(),
    }
    return gate, metadata
