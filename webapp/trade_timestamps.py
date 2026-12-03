"""Consistent Indian-market timestamp presentation, preserving source evidence."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from core.market_timestamp import market_timestamp

IST = ZoneInfo("Asia/Kolkata")
TRADE_TIME_FIELDS = frozenset(
    {
        "entry_at",
        "exit_at",
        "entry_signal_at",
        "bar_at",
        "exit_signal_at",
        "created_at",
        "started_at",
        "finished_at",
        "updated_at",
        "closed_at",
        "opened_at",
        "first_entry_at",
        "last_exit_at",
        "realized_at",
        "entry_time",
        "exit_time",
        "entry_date",
        "exit_date",
        "order_timestamp",
        "exchange_timestamp",
        "exchange_update_timestamp",
        "fill_timestamp",
    }
)


def display_market_time(value, *, daily: bool = False) -> str:
    if (
        value is None
        or value is pd.NA
        or value is pd.NaT
        or (isinstance(value, float) and math.isnan(value))
        or (isinstance(value, str) and not value.strip())
    ):
        return "—"
    stamp = market_timestamp(value)
    if stamp is None:
        return "Invalid timestamp"
    only_date = isinstance(value, date) and not isinstance(value, datetime)
    only_date = only_date or bool(
        re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value).strip())
    )
    if daily:
        return stamp.strftime("%d %b %Y") + " (daily bar, IST)"
    if only_date:
        return stamp.strftime("%d %b %Y") + " (time unavailable)"
    return stamp.strftime("%d %b %Y, %H:%M:%S IST")


def format_trade_frame(frame: pd.DataFrame, *, daily: bool = False) -> pd.DataFrame:
    result = frame.copy()
    for field in TRADE_TIME_FIELDS.intersection(result.columns):
        result[field] = result[field].map(
            lambda value: display_market_time(value, daily=daily)
        )
    return result


def export_trade_frame(frame: pd.DataFrame, *, daily: bool = False) -> pd.DataFrame:
    """Keep raw timestamps and add explicit, human-readable IST columns."""
    result = frame.copy()
    for field in sorted(TRADE_TIME_FIELDS.intersection(result.columns)):
        # Idempotent when a caller already prepared this export.
        column = field + "_ist"
        if column not in result:
            result[column] = result[field].map(
                lambda value: display_market_time(value, daily=daily)
            )
    return result
