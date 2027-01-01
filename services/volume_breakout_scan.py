"""Research scan for full NSE opening-block volume breakouts."""

from datetime import datetime, time

import pandas as pd

from indicators.approved_strategies import reference_maps
from scanner.four_hour_volume import breakout, opening_blocks
from providers.kite_scan_pacing import paced_kite_scan
from services.streak_scans import IST, _bars
from services.trading_calendar import latest_completed_session


def run_volume_scan(definition, symbols, technical, *, now=None, include_signal=False):
    now = now or datetime.now(IST)
    session = latest_completed_session(now, close_time=time(13, 15))
    expected = pd.Timestamp(datetime.combine(session, time(9, 15), IST))
    with paced_kite_scan():
        history, _ = technical.market_data.batch_candles_with_errors(
            symbols=symbols, period="55d", interval="15m"
        )
        daily, _ = technical.market_data.batch_candles_with_errors(
            symbols=symbols, period="120d", interval="1d"
        )
    rows = []
    for symbol in symbols:
        row = {"symbol": symbol, "status": "unavailable"}
        rows.append(row)
        if symbol not in history or symbol not in daily:
            row["reason"] = "Kite candle history unavailable"
            continue
        try:
            blocks = opening_blocks(history[symbol], now)
            if len(blocks) < 21 or blocks.index[-1] != expected:
                raise ValueError(
                    "Requires 21 complete opening blocks, including the latest session"
                )
            days = _bars(technical, daily[symbol], "1d", now)
            month = expected.tz_localize(None).to_period("M")
            pivots = reference_maps(days.loc[days.index.date < expected.date()])[
                "MONTH"
            ].get(month.ordinal - 1)
            if not pivots:
                raise ValueError("Previous-month Fibonacci pivots unavailable")
            signal = breakout(blocks, {k: v for k, v in pivots.items() if k != "LOW"})
            multiple = signal["volume_multiple"] if signal else None
            row.update(
                status="match"
                if multiple is not None and multiple >= definition["volumeMultiple"]
                else "no_match",
                close=float(blocks.close.iloc[-1]),
                metric=multiple,
                **({"signal": signal} if include_signal else {}),
            )
        except (ValueError, KeyError, TypeError) as error:
            row["reason"] = (
                str(error) if type(error) is ValueError else "Invalid candle data"
            )
    return {
        "scanner_id": definition["id"],
        "candle_at": (expected + pd.Timedelta(hours=4)).isoformat(),
        "rows": rows,
        "metric_unit": "×",
    }


class VolumeScanJob:
    """One shared in-memory run for both thresholds on the Research worker."""

    def __init__(self, technical_getter, members_getter):
        from threading import Lock

        self._lock = Lock()
        self._technical_getter = technical_getter
        self._members_getter = members_getter
        self._state = {"status": "idle"}
        self._session = None

    def status(self, definition):
        with self._lock:
            state = self._state
        if state["status"] != "completed":
            return state
        base = state["result"]
        rows = [
            {**row, "status": "no_match"}
            if row["status"] == "match" and row["metric"] < definition["volumeMultiple"]
            else row
            for row in base["rows"]
        ]
        return {
            "status": "completed",
            "result": {**base, "rows": rows, "scanner_id": definition["id"]},
        }

    def start(self, definition, *, now=None):
        from threading import Thread

        now = now or datetime.now(IST)
        session = latest_completed_session(now, close_time=time(13, 15))
        with self._lock:
            active = self._state["status"] == "running"
            cached = self._state["status"] == "completed" and self._session == session
            if not active and not cached:
                self._session = session
                self._state = {"status": "running"}
                Thread(
                    target=self._run, args=(now,), name="volume-scan", daemon=True
                ).start()
        return self.status(definition)

    def _run(self, now):
        from services.streak_scans import SCAN_LOCK

        try:
            with SCAN_LOCK:
                symbols = self._members_getter()
                technical = self._technical_getter()
                rows = []
                for offset in range(0, len(symbols), 10):
                    result = run_volume_scan(
                        {"id": "volume", "volumeMultiple": 2},
                        symbols[offset : offset + 10],
                        technical,
                        now=now,
                    )
                    rows.extend(result["rows"])
                    with self._lock:
                        self._state = {
                            "status": "running",
                            "evaluated": len(rows),
                            "total": len(symbols),
                        }
                result = {**result, "rows": rows}
            if all(row["status"] == "unavailable" for row in result["rows"]):
                state = {
                    "status": "failed",
                    "detail": "Kite candle data was unavailable for all stocks.",
                }
            else:
                state = {"status": "completed", "result": result}
        except Exception:
            state = {
                "status": "failed",
                "detail": "Volume scan failed. Check Kite and market-data readiness.",
            }
        with self._lock:
            self._state = state
