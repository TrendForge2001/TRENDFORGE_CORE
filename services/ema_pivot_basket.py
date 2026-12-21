"""Daily Net Volume variants with monthly or yearly Fibonacci pivots."""

import hashlib
from datetime import datetime

import numpy as np

from indicators.fibonacci_extensions import extend_levels
from indicators.monthly_fibonacci import attach_monthly_levels, monthly_levels
from indicators.yearly_fibonacci import annual_levels, attach_levels
from providers.nse_broad_market_constituents import INDEX_CONFIGS
from scanner import netvol_ema_rsi_pivot as netvol
from scanner.portfolio_policy import number
from services.streak_scans import FIELDS, IST, _bars, _expected_bar

UNIVERSE = "NIFTY 500"
BATCH_SIZE = 5


def snapshot(catalog):
    membership = catalog.load(UNIVERSE)
    rows = membership["members"]
    names = {row["symbol"]: row.get("name") or row["symbol"] for row in rows}
    config = INDEX_CONFIGS[UNIVERSE]
    symbols = sorted(names)
    count = len(symbols)
    if count != len(rows) or not config.minimum_count <= count <= config.maximum_count:
        raise ValueError("NIFTY 500 constituent coverage is incomplete or invalid")
    revision = hashlib.sha256(",".join(symbols).encode()).hexdigest()
    return names, revision, bool(membership.get("stale"))


def evaluate(bars, *, strategy_id=netvol.STRATEGY_ID):
    from scanner.paper_scope import ALL_IDS, EXPANSION_IDS, all_enabled

    if strategy_id == "all":
        if not all_enabled():
            raise ValueError("All-strategy paper scope is not enabled")
        variants = []
        for key in sorted(ALL_IDS):
            try:
                variants.append(evaluate(bars, strategy_id=key))
            except (ValueError, TypeError, KeyError):
                variants.append(
                    {
                        "strategy_id": key,
                        "status": "unavailable",
                        "reason": "Completed indicator evidence unavailable",
                    }
                )
        candidates = [item for item in variants if item.get("status") == "candidate"]
        primary = (
            max(candidates, key=lambda item: item["first_target_r"])
            if candidates
            else variants[0]
        )
        return {
            **primary,
            "strategy_candidates": candidates,
            "strategy_evaluations": [
                {
                    "strategy_id": key,
                    "status": item["status"],
                    "reason": item.get("reason"),
                }
                for key, item in zip(sorted(ALL_IDS), variants, strict=True)
            ],
        }
    if strategy_id in EXPANSION_IDS:
        return evaluate_expansion(bars, strategy_id)
    fast_span, slow_span, period = netvol.parameters(strategy_id)
    period_name = "yearly" if period == "YEAR" else "monthly"
    if len(bars) < slow_span:
        return {
            "status": "unavailable",
            "reason": f"Fewer than {slow_span} daily candles",
        }
    pivots = annual_levels(bars) if period == "YEAR" else monthly_levels(bars)
    frame = (
        attach_levels(netvol.add_indicators(bars), pivots)
        if period == "YEAR"
        else attach_monthly_levels(netvol.add_indicators(bars), pivots)
    )
    result = netvol.signal(frame, weekly=False, tick=0.05, strategy_id=strategy_id)
    values, checks = result["indicators"], result["evidence"]
    if not checks["native_indicator_warmup"]:
        return {"status": "unavailable", "reason": "Daily indicator warm-up incomplete"}
    ema_evidence = {
        "signal_close": values["close"],
        "ema20": values.get("EMA_20"),
        "ema50": values["EMA_50"],
        "ema100": values.get("EMA_100"),
        "fast_ema": values[f"EMA_{fast_span}"],
        "slow_ema": values[f"EMA_{slow_span}"],
        "strategy_id": strategy_id,
    }
    if not checks["ema_trend_and_extension"]:
        return {
            **ema_evidence,
            "status": "ema_filtered",
            "reason": (
                f"EMA{fast_span} must exceed EMA{slow_span} "
                f"and close must be within 8% above EMA{fast_span}"
            ),
        }
    volume, average = values["volume"], values["VOL_SMA_20_PREV"]
    close = values["close"]
    item = {
        **ema_evidence,
        "signal_close": close,
        "rsi": values["RSI_WILDER_14"],
        "volume": volume,
        "volume_ma20": average,
        "volume_multiple": volume / average if average > 0 else None,
        "net_volume": values["NET_VOLUME"],
        "net_volume_sum_5": values["NET_VOLUME_SUM_5"],
        "rsi_passed": checks["rsi_momentum"],
        "volume_passed": checks["buying_volume"],
    }
    if not (item["rsi_passed"] and item["volume_passed"]):
        return {
            **item,
            "status": "momentum_filtered",
            "reason": ". ".join(
                message
                for key, message in (
                    ("rsi_momentum", "RSI must be 50–70 with positive momentum"),
                    (
                        "buying_volume",
                        "Signed volume must exceed 1.2 times prior SMA20 "
                        "with a positive 5-day sum",
                    ),
                )
                if not checks[key]
            ),
        }
    if not pivots.get(
        bars.index[-1].year
        if period == "YEAR"
        else str(bars.index[-1].tz_localize(None).to_period("M"))
    ):
        return {
            **item,
            "status": "unavailable",
            "reason": f"Prior calendar-{period_name} pivot history unavailable",
        }
    if result["signal"] != "BUY":
        return {
            **item,
            "status": "wait",
            "entry": close,
            "reason": ". ".join(
                message
                for key, message in (
                    (
                        "pivot_reclaim",
                        f"No completed bounce or breakout at {period_name} S1, P or R1",
                    ),
                    (
                        "headroom_to_first_target",
                        f"No valid S2/S3 stop or less than 1.5R to the first "
                        f"{period_name} target",
                    ),
                )
                if not checks[key]
            ),
        }
    previous = frame.iloc[-2]
    evidence = {
        "strategy_id": strategy_id,
        "row": values,
        "previous": {
            key: number(previous.get(key)) for key in ("close", "RSI_WILDER_14")
        },
    }
    plan = result["entry_plan"]
    return {
        **item,
        "status": "candidate",
        "entry": close,
        "pivot": plan["entry_pivot"],
        "exit": plan["partial_target"] or plan["target2"],
        "final_exit": plan["target2"],
        "stop_reference": plan["stoploss"],
        "stop_reference_name": plan.get("stop_reference_name"),
        "first_target_r": plan["reward_risk"],
        "signal_evidence": evidence,
        "pivot_extensions": {
            k: v
            for k, v in extend_levels(plan["pivot_levels"]).items()
            if k in {"R4", "R5", "R6", "S4", "S5", "S6"}
        },
    }


def scan_batch(
    symbols,
    technical,
    quote_getter,
    *,
    candle_at,
    now=None,
    strategy_id=netvol.STRATEGY_ID,
):
    now = now or datetime.now(IST)
    expected = _expected_bar(now, "1d")
    if expected.date().isoformat() != candle_at:
        raise ValueError("The completed daily session changed. Restart the basket scan")
    from scanner import positional_paper
    nifty50 = None
    if positional_paper.enabled():
        from providers.stock_list_catalog import operational_catalog

        membership = operational_catalog().load("NIFTY 50")
        nifty50 = {row["symbol"] for row in membership["members"]}
        if not 45 <= len(nifty50) <= 55:
            raise ValueError("Official NIFTY 50 constituent evidence unavailable")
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
            if positional_paper.enabled():
                from services.positional_paper_signals import evaluate as positional_evaluate

                result = positional_evaluate(bars, symbol, strategy_id=strategy_id, now=now, nifty50=nifty50)
            else:
                result = evaluate(bars, strategy_id=strategy_id)
            if result.get("strategy_candidates"):
                result["strategy_candidates"] = [
                    {"symbol": symbol, **item} for item in result["strategy_candidates"]
                ]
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
                "rows": [
                    candidate
                    for row in run["rows"]
                    for candidate in (
                        row.get("strategy_candidates")
                        if "strategy_candidates" in row
                        else [row]
                    )
                    if candidate["status"] == "candidate"
                ],
                "evaluated": sum(row["status"] != "unavailable" for row in run["rows"]),
            }
    database.execute(
        """INSERT INTO settings(key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value=excluded.value, updated_at=excluded.updated_at""",
        (BASKET_KEY, json.dumps(record, allow_nan=False)),
    )
    return record


def evaluate_expansion(bars, strategy_id):
    from scanner import expansion_setups as rules

    if len(bars) < 60:
        return {
            "strategy_id": strategy_id,
            "status": "unavailable",
            "reason": "Daily indicator warm-up incomplete",
        }
    frame = rules.prepare(bars, strategy_id)
    current, prior = frame.iloc[-1], frame.iloc[-2]
    result = rules.evaluate(prior, current, strategy_id, 0.05)
    checks = result["checks"]
    if result["signal"] != "BUY":
        return {
            "strategy_id": strategy_id,
            "status": "wait" if checks["native_indicator_warmup"] else "unavailable",
            "signal_close": number(current["close"]),
            "reason": ", ".join(key for key, passed in checks.items() if not passed),
        }
    plan = result["entry_plan"]
    values = {
        key: number(current.get(key))
        for key in (
            *rules.SETUPS[strategy_id][1],
            "open",
            "high",
            "low",
            "close",
            "volume",
        )
    }
    # Candlestick flags must retain a JSON-native Boolean in the frozen evidence.
    for key in ("HAMMER", "BULLISH_ENGULFING"):
        if key in values:
            values[key] = bool(current[key])
    return {
        "strategy_id": strategy_id,
        "status": "candidate",
        "signal_close": values["close"],
        "entry": values["close"],
        "exit": plan["target2"],
        "final_exit": plan["target2"],
        "stop_reference": plan["stoploss"],
        "first_target_r": plan["reward_risk"],
        "signal_evidence": {
            "strategy_id": strategy_id,
            "row": values,
            "previous": {
                key: number(prior.get(key))
                for key in (*rules.SETUPS[strategy_id][1], "close")
            },
        },
    }
