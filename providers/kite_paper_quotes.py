"""Timestamp-verified Kite quotes for simulated fills and exits."""

from __future__ import annotations

import time
from datetime import datetime
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

from config.scanner_capacity import QUOTE_BATCH_SIZE


class QuoteUnavailable(ValueError):
    """A fixed public reason; no upstream message or credential is retained."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class FreshKitePaperQuotes:
    MARKET_TZ = ZoneInfo("Asia/Kolkata")

    def __init__(self, broker: Any, *, max_age_seconds: float = 60.0):
        self.broker = broker
        if not isfinite(max_age_seconds) or not 1 <= max_age_seconds <= 120:
            raise ValueError("Quote age must be between 1 and 120 seconds")
        self.max_age_seconds = max_age_seconds

    def prices(self, instruments: list[str], *, now: datetime | None = None) -> dict:
        quotes, failures = self.prices_with_failures(instruments, now=now)
        if failures:
            raise next(iter(failures.values()))
        return quotes

    def prices_with_failures(
        self, instruments: list[str], *, now: datetime | None = None
    ):
        current = now or datetime.now(self.MARKET_TZ)
        current = (
            current.replace(tzinfo=self.MARKET_TZ)
            if current.tzinfo is None
            else current.astimezone(self.MARKET_TZ)
        )
        instruments = list(dict.fromkeys(instruments))
        raw = {}
        last_started = 0.0
        for offset in range(0, len(instruments), QUOTE_BATCH_SIZE):
            if offset:
                time.sleep(max(0.0, 1.05 - (time.monotonic() - last_started)))
            last_started = time.monotonic()
            batch = self.broker.quote(instruments[offset : offset + QUOTE_BATCH_SIZE])
            if not isinstance(batch, dict):
                raise QuoteUnavailable(
                    "QUOTE_UNAVAILABLE", "Kite quote response is unavailable"
                )
            raw.update(batch)
        output, failures = {}, {}
        for instrument in instruments:
            try:
                output[instrument] = self._validated_quote(raw.get(instrument), current)
            except QuoteUnavailable as exc:
                failures[instrument] = exc
        return output, failures

    def _validated_quote(self, row, current):
        if not isinstance(row, dict):
            raise QuoteUnavailable(
                "QUOTE_UNAVAILABLE", "A current Kite quote is unavailable"
            )
        price = row.get("last_price")
        stamp = row.get("timestamp")
        if isinstance(price, bool):
            raise QuoteUnavailable("QUOTE_INVALID", "Kite quote price is invalid")
        try:
            price = float(price)
            stamp = (
                stamp
                if isinstance(stamp, datetime)
                else datetime.fromisoformat(str(stamp))
            )
            stamp = (
                stamp.replace(tzinfo=self.MARKET_TZ)
                if stamp.tzinfo is None
                else stamp.astimezone(self.MARKET_TZ)
            )
        except (ValueError, TypeError, OverflowError):
            raise QuoteUnavailable(
                "QUOTE_INVALID", "Kite quote price or timestamp is invalid"
            ) from None
        if not isfinite(price) or price <= 0:
            raise QuoteUnavailable("QUOTE_INVALID", "Kite quote price is invalid")
        if not -5 <= (current - stamp).total_seconds() <= self.max_age_seconds:
            raise QuoteUnavailable("QUOTE_STALE", "Kite quote is stale or invalid")
        return {"last_price": price, "timestamp": stamp.isoformat()}

    def safe_ltp(self, instruments: list[str]) -> dict:
        return self.prices(instruments)
