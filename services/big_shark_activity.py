"""Actual disclosed trade ingestion; no holdings inference or external requests."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from io import StringIO
from zoneinfo import ZoneInfo

from core.disclosed_trades import _amount as _amount
from core.disclosed_trades import _day, _name, normalise_records
from core.disclosed_trades import _label as _label
from core.disclosed_trades import parse_csv as parse_csv
from core.disclosed_trades import timestamp as timestamp
from services.big_shark_portfolio import calculate_signals
from services.trading_calendar import latest_completed_session

TZ = ZoneInfo("Asia/Kolkata")
TRADE_HEADERS = (
    "Trade Date",
    "Symbol",
    "Stock Name",
    "Investor Name",
    "Side",
    "Quantity",
    "Price (₹)",
    "Disclosure Time",
    "Trade ID",
)
SOURCES = ("NSE_BULK", "NSE_BLOCK", "OWNER_CSV")
MAX_RECORDS = 10000
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9&.\-]{0,24}")


def activity_view(snapshot, *, now=None):
    """Upgrade earlier private snapshots without inventing missing evidence."""
    snapshot = copy.deepcopy(snapshot)
    current = (now or datetime.now(UTC)).astimezone(TZ)
    expected = latest_completed_session(current)
    for row in snapshot.get("signals", []):
        row.setdefault("activity_signal", row.get("signal", "NO_DATA"))
        row.setdefault("technical_confirmation", "NOT_CHECKED")
        row.setdefault("disclosure_time", None)
        row.setdefault("disclosure_time_basis", "UNKNOWN")
        row.setdefault("first_seen_at", snapshot.get("imported_at"))
        row.setdefault(
            "data_coverage",
            "OWNER_SUPPLIED_WINDOW"
            if row.get("coverage_complete")
            else "NO_TRADE_DATA"
            if not row.get("observations")
            else "PARTIAL_INPUT",
        )
        row.setdefault("technical_evidence", {})
        bar = row["technical_evidence"].get("bar_closed_at")
        if row["technical_confirmation"] in {"BUY_CONFIRMED", "SELL_EXIT_CONFIRMED"}:
            try:
                checked_bar = datetime.fromisoformat(bar).astimezone(TZ).date()
            except (ValueError, TypeError):
                checked_bar = None
            from services.big_shark_confirmation import RULE

            if checked_bar != expected or row["technical_evidence"].get("rule") != RULE:
                row["technical_confirmation"] = "STALE_DATA"
    return snapshot


def import_records(
    snapshot,
    records,
    *,
    source,
    metric,
    aliases=None,
    period_start=None,
    period_end=None,
    default_disclosed_at=None,
    now=None,
):
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Import clock must include a timezone.")
    if source not in SOURCES or metric not in {"quantity", "value"}:
        raise ValueError("Choose a supported trade source and quantity/value metric.")
    rows, duplicates = normalise_records(
        records, now=now, default_disclosed_at=default_disclosed_at
    )
    start = (
        _day(period_start) if period_start else min(_day(r["trade_date"]) for r in rows)
    )
    end = _day(period_end) if period_end else max(_day(r["trade_date"]) for r in rows)
    if start > end or end > now.astimezone(TZ).date():
        raise ValueError("Choose an ordered reporting window without future dates.")
    if any(not start <= _day(r["trade_date"]) <= end for r in rows):
        raise ValueError("CSV records fall outside the selected reporting window.")
    tracked = {
        _name(r[1]): str(r[1]) for r in snapshot.get("investor_rows", []) if r[1]
    }
    tracked.update(
        {_name(r[1]): str(r[1]) for r in snapshot.get("stock_rows", []) if r[1]}
    )
    names = {}
    for original, target in (aliases or {}).items():
        if (
            not isinstance(original, str)
            or not isinstance(target, str)
            or _name(target) not in tracked
        ):
            raise ValueError(
                "Each investor alias must target a tracked portfolio investor."
            )
        key = _name(original)
        if key in names and names[key] != _name(target):
            raise ValueError("Conflicting investor aliases require correction.")
        names[key] = _name(target)
    matched, unmatched = [], set()
    for row in rows:
        key = names.get(_name(row["investor_name"]), _name(row["investor_name"]))
        if key not in tracked:
            unmatched.add(row["investor_name"])
            continue
        matched.append({**row, "matched_investor": tracked[key]})
    if not matched:
        raise ValueError(
            "No tracked Big Shark investors matched. Supply verified aliases."
        )
    if metric == "value" and any(r["value_inr"] is None for r in matched):
        raise ValueError(
            "INR value comparisons require a reported price for every matched trade."
        )
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "records": rows,
                "matches": matched,
                "source": source,
                "metric": metric,
                "window": [start.isoformat(), end.isoformat()],
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    if snapshot.get("activity_import_fingerprint") == fingerprint:
        return snapshot
    result = activity_view(snapshot, now=now)
    result.pop("snapshot_id", None)
    known_names = {_name(r["stock"]): r for r in result["signals"]}
    symbol_names = {
        r["symbol"]: r["stock"] for r in result["signals"] if r.get("symbol")
    }
    group = defaultdict(list)
    for row in matched:
        label = symbol_names.get(row["symbol"])
        if label is None:
            previous = known_names.get(_name(row["stock_name"]))
            label = previous["stock"] if previous else row["stock_name"]
        if any(
            name.casefold() == label.casefold() and code != row["symbol"]
            for code, name in symbol_names.items()
        ):
            raise ValueError("A stock name maps to conflicting exchange symbols.")
        symbol_names[row["symbol"]] = label
        group[(row["symbol"], row["matched_investor"])].append(row)
    flows = []
    for (symbol, investor), trades in group.items():
        amounts = [
            sum(Decimal(str(t[key] or 0)) for t in trades if t["side"] == side)
            for key in ("quantity", "value_inr")
            for side in ("BUY", "SELL")
        ]
        if any(amount > Decimal("1e15") for amount in amounts):
            raise ValueError("Aggregated trade amount exceeds the supported limit.")
        values = [float(a) for a in amounts]
        if any(t["value_inr"] is None for t in trades):
            values[2:] = [None, None]
        flows.append(
            [
                symbol_names[symbol],
                investor,
                *values,
                start.isoformat(),
                end.isoformat(),
            ]
        )
    mappings = {r["stock"]: r["symbol"] for r in result["signals"] if r.get("symbol")}
    mappings.update({name: symbol for symbol, name in symbol_names.items()})
    signals, _ = calculate_signals(
        flows,
        mappings,
        metric=metric,
        stock_names=[r["stock"] for r in result["signals"]],
        as_of=now.astimezone(TZ).date(),
    )
    for row in signals:
        relevant = [r for r in matched if r["symbol"] == row.get("symbol")]
        times = [r["disclosed_at"] for r in relevant]
        row.update(
            {
                "activity_signal": row["signal"],
                "technical_confirmation": "NOT_CHECKED",
                "technical_evidence": {},
                "data_coverage": "DISCLOSED_ONLY"
                if relevant
                else "NO_MATCHING_DISCLOSURE",
                "coverage_complete": False,
                "reported_observations_complete": bool(relevant),
                "disclosure_time": max(times) if times and all(times) else None,
                "known_disclosure_times": sum(bool(t) for t in times),
                "disclosure_time_basis": "SOURCE_SUPPLIED_UNVERIFIED"
                if times and all(times)
                else "UNKNOWN",
                "first_seen_at": now.astimezone(UTC).isoformat(),
                "status": "Compared disclosed trades only; undisclosed trading "
                "is unknown"
                if relevant
                else "No matching disclosure in this import",
            }
        )
    result.update(
        {
            "signals": signals,
            "metric": metric,
            "trade_flow_rows": flows,
            "trade_records": matched,
            "activity_import_fingerprint": fingerprint,
            "source_sha256": fingerprint,
            "imported_at": now.astimezone(UTC).isoformat(),
            "activity_source": source,
            "activity_window": {"start": start.isoformat(), "end": end.isoformat()},
            "activity_import": {
                "matched_records": len(matched),
                "unmatched_records": len(rows) - len(matched),
                "unmatched_investors": sorted(unmatched),
                "duplicate_records_ignored": duplicates,
            },
            "refresh_status": "uploaded_trade_disclosures_not_a_live_feed",
            "counts": {
                s: sum(r["signal"] == s for r in signals)
                for s in ("BUY", "SELL", "HOLD", "NO_DATA")
            },
            "execution_enabled": False,
        }
    )
    return result


def trade_template_bytes():
    output = StringIO()
    csv.writer(output).writerow(TRADE_HEADERS)
    return output.getvalue().encode("utf-8-sig")
