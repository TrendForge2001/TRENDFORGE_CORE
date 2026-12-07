"""Daily EMA proximity, momentum and annual pivot strategy screening."""

import hashlib
from datetime import datetime

import numpy as np

from indicators.ema_pivot import wilder_rsi14
from indicators.yearly_fibonacci import annual_levels
from providers.nse_broad_market_constituents import INDEX_CONFIGS
from scanner.portfolio_policy import number
from scanner.vwma_yearly import stop_conditions
from services import basket_paper_plan
from services.streak_scans import FIELDS, IST, _bars, _expected_bar

UNIVERSE = "NIFTY TOTAL MARKET"
BATCH_SIZE = 5


def snapshot(catalog):
    try:
        membership = catalog.load(UNIVERSE)
    except (RuntimeError, ValueError):
        # NSE defines Total Market as these two disjoint indices.
        parts = [catalog.load(name) for name in ("NIFTY 500", "NIFTY MICROCAP 250")]
        membership = {
            "members": [row for part in parts for row in part["members"]],
            "stale": any(part.get("stale") for part in parts),
        }
    rows = membership["members"]
    names = {row["symbol"]: row.get("name") or row["symbol"] for row in rows}
    config = INDEX_CONFIGS[UNIVERSE]
    symbols = sorted(names)
    count = len(symbols)
    if count != len(rows) or not config.minimum_count <= count <= config.maximum_count:
        raise ValueError(
            "Nifty Total Market constituent coverage is incomplete or invalid"
        )
    revision = hashlib.sha256(",".join(symbols).encode()).hexdigest()
    return names, revision, bool(membership.get("stale"))


def evaluate(bars):
    """Apply the entry filters and retain concrete reasons when a setup waits."""
    prices = bars["close"]
    close = float(prices.iat[-1])
    if len(bars) < 50:
        return {"status": "unavailable", "reason": "Fewer than 50 daily candles"}
    for length in (20, 50):
        average = float(prices.ewm(span=length, adjust=False).mean().iat[-1])
        if not average < close <= average * 1.01:
            return {"status": "ema_filtered"}
    rsi = float(wilder_rsi14(prices).iat[-1])
    average_volume = float(bars["volume"].iloc[-20:].mean())
    volume = float(bars["volume"].iat[-1])
    rsi_passed = rsi > 50
    volume_passed = average_volume > 0 and volume > average_volume
    item = {
        "signal_close": close,
        "rsi": rsi,
        "volume": volume,
        "volume_ma20": average_volume,
        "volume_multiple": volume / average_volume if average_volume > 0 else None,
        "rsi_passed": rsi_passed,
        "volume_passed": volume_passed,
    }
    if not (rsi_passed and volume_passed):
        return {**item, "status": "momentum_filtered"}
    pivots = annual_levels(bars).get(bars.index[-1].year)
    if not pivots:
        return {
            **item,
            "status": "unavailable",
            "reason": "Prior calendar-year pivot history unavailable",
        }
    levels = {
        name: value
        for name, raw in pivots.items()
        if (value := number(raw)) is not None and value > 0
    }
    row = dict(bars.iloc[-1])
    row.update({f"FIB_YEAR_{name}": level for name, level in levels.items()})
    row.update(RSI_WILDER_14=rsi, VOL_SMA_20=average_volume)
    anchor_name, anchor = max(
        ((name, level) for name, level in levels.items() if level < close),
        key=lambda item: item[1],
        default=(None, None),
    )
    stop = next(
        (
            levels.get(name)
            for name in ("S2", "S3")
            if levels.get(name) is not None and 0 < levels[name] < close
        ),
        None,
    )
    r1, r2, r3 = (levels.get(name) for name in ("R1", "R2", "R3"))
    setup = {
        **item,
        "entry": close,
        "pivot": anchor,
        "pivot_name": anchor_name,
        "exit": r1,
        "second_exit": r2,
        "final_exit": r3,
        "stop_reference": stop,
    }
    # The basket has its own S1/P entry map, separate from VWMA retest rules.
    blocked = []
    try:
        plan = basket_paper_plan.plan_at_fill({"pivot_levels": levels}, close)
    except ValueError as exc:
        plan = None
        blocked.append(str(exc))
    if plan:
        stop = plan["stoploss"]
        setup.update(
            pivot=plan["entry_pivot"],
            pivot_name=plan["entry_pivot_name"],
            exit=plan["partial_target"] or plan["target2"],
            second_exit=plan["second_target"],
            final_exit=plan["target2"],
            stop_reference=stop,
            first_target_r=((plan["partial_target"] or plan["target2"]) - close)
            / plan["risk_per_share"],
            target_name=plan["partial_target_name"] or plan["final_target_name"],
            second_target_name=plan["second_target_name"],
            final_target_name=plan["final_target_name"],
            stop_reference_name=plan["stop_reference_name"],
        )
    if any(stop_conditions(bars.iloc[-2], row, stop).values()):
        blocked.append("A conditional breakdown is present")
    if blocked:
        return {**setup, "status": "wait", "reason": ". ".join(blocked)}
    return {**setup, "status": "candidate", "pivot_levels": plan["pivot_levels"]}


def scan_batch(symbols, technical, quote_getter, *, candle_at, now=None):
    now = now or datetime.now(IST)
    expected = _expected_bar(now, "1d")
    if expected.date().isoformat() != candle_at:
        raise ValueError("The completed daily session changed. Restart the basket scan")
    rows = []
    for symbol in symbols:
        try:
            frame = technical.market_data.candles(symbol, period="900d", interval="1d")
            bars = _bars(technical, frame, "1d", now)
            fields = bars[FIELDS + ["volume"]]
            if (
                bars.empty
                or bars.index[-1] != expected
                or not np.isfinite(fields.to_numpy(dtype=float)).all()
                or (fields[FIELDS] <= 0).any().any()
                or (fields["volume"] < 0).any()
            ):
                raise ValueError(
                    "Latest completed daily candle or valid OHLCV unavailable"
                )
            result = evaluate(bars)
        except Exception:
            result = {
                "status": "unavailable",
                "reason": "Completed Kite candle history unavailable",
            }
        rows.append({"symbol": symbol, **result})
    selected = [row for row in rows if row["status"] in {"candidate", "wait"}]
    if selected and quote_getter is not None:
        try:
            quotes = quote_getter().quote([f"NSE:{row['symbol']}" for row in selected])
        except Exception:
            quotes = {}
        for row in selected:
            quote = quotes.get(f"NSE:{row['symbol']}", {})
            last = quote.get("last_price")
            row["ltp"] = (
                float(last)
                if isinstance(last, (int, float)) and np.isfinite(last) and last > 0
                else None
            )
            stamp = quote.get("timestamp")
            row["ltp_at"] = str(stamp) if stamp else None
    return rows


BASKET_KEY = "streak.ema_pivot_basket.latest"


def saved_basket(database):
    import json

    row = database.fetchone("SELECT value FROM settings WHERE key=?", (BASKET_KEY,))
    return json.loads(row["value"]) if row else {}


def save_batch(database, saved, run_id, scope, offset, rows):
    import json

    run = saved.get("active")
    if not run or run["id"] != run_id:
        run = {"id": run_id, "scope": scope, "rows": []}
    if len(run["rows"]) != offset:
        raise ValueError("Saved basket progress changed. Reload the saved scan.")
    run["rows"].extend(rows)
    record = {"active": run, "completed": saved.get("completed")}
    if saved.get("paper"):
        record["paper"] = saved["paper"]
    if len(run["rows"]) == scope["count"] and any(
        row.get("status") != "unavailable" for row in run["rows"]
    ):
        record["completed"] = run
        record["active"] = None
        if run["scope"].get("paper_requested_at"):
            record["paper"] = {
                "id": run["id"],
                "scope": run["scope"],
                "rows": [row for row in run["rows"] if row["status"] == "candidate"],
                "evaluated": sum(row["status"] != "unavailable" for row in run["rows"]),
            }
    database.execute(
        """INSERT INTO settings(key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value=excluded.value, updated_at=excluded.updated_at""",
        (BASKET_KEY, json.dumps(record, allow_nan=False)),
    )
    return record
