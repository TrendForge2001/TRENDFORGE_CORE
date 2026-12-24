"""Deliver a completed, opted-in basket once to the shared paper account."""

import hashlib
import json
import os
from datetime import datetime

from providers.kite_scan_pacing import paced_kite_scan
from scanner.netvol_ema_rsi_pivot import MIN_PAPER_ENTRY, add_indicators
from scanner.positional_core import priority
from scanner.portfolio_policy import number
from services import basket_paper_plan
from services.ema_pivot_basket import saved_basket
from services.paper_research_policy import MINIMUM_COVERAGE
from services.streak_scans import _bars, _expected_bar

RECEIPT = "paper.basket:"


def enabled():
    return os.getenv("TRENDFORGE_PAPER_BASKET_ENABLED", "").lower() == "true"


def pending(repository):
    return saved_basket(repository.db).get("paper") if enabled() else None


def status(repository, stopped_at):
    run = pending(repository)
    if not run:
        return {"status": "idle"}
    consumed = repository.load_state(RECEIPT + run["id"])
    result = (consumed or {}).get("payload", {})
    if (
        not result
        and stopped_at
        and datetime.fromisoformat(run["scope"]["paper_requested_at"]) <= stopped_at
    ):
        result = {"status": "cancelled"}
    return {
        "status": "queued",
        "run_id": run["id"],
        "candidate_count": len(run["rows"]),
        **result,
    }


def nifty_regime_blocker(scanner, now, *, allow_equal=False):
    try:
        with paced_kite_scan():
            frame = scanner.market_data.candles(
                "NIFTY 50", period="420d", interval="1d"
            )
        bars = _bars(scanner, frame, "1d", now)
        if len(bars) < 50 or bars.index[-1] != _expected_bar(now, "1d"):
            return "nifty_50_completed_candles_unavailable"
        last = add_indicators(bars).iloc[-1]
        close, ema, rsi = (
            number(last.get(key)) for key in ("close", "EMA_50", "RSI_WILDER_14")
        )
        if None in (close, ema, rsi) or min(close, ema) <= 0:
            return "nifty_50_completed_candles_unavailable"
    except (RuntimeError, ValueError, TypeError, KeyError, AttributeError, OSError):
        return "nifty_50_completed_candles_unavailable"
    if close < ema if allow_equal else close <= ema:
        return "nifty_50_below_ema50" if allow_equal else "nifty_50_below_or_at_ema50"
    if rsi < 48 if allow_equal else rsi <= 48:
        return "nifty_50_rsi_below_48" if allow_equal else "nifty_50_rsi_not_above_48"
    return None


def deliver(repository, auto_entry, quotes, *, now, stopped_at, guard, scanner):
    run = pending(repository)
    if not run:
        return
    from services.basket_scan_worker import job_status

    background = job_status(repository.db, run["id"])
    if background is not None and background != "completed":
        return
    scope = run["scope"]
    if stopped_at and datetime.fromisoformat(scope["paper_requested_at"]) <= stopped_at:
        return
    key = RECEIPT + run["id"]
    previous = (repository.load_state(key) or {}).get("payload", {})
    if previous and previous.get("status") not in {
        "executed",
        "no_entries",
        "processing",
    }:
        return
    if auto_entry.account_entry_limits(now)["reasons"]:
        return
    snapshot = auto_entry.paper_service.runtime.snapshot()
    turnover = {
        "entries": auto_entry._repository().entries_for_date(now.date().isoformat()),
        "positions": sorted(
            (row["symbol"], row["quantity"]) for row in snapshot["positions"]
        ),
    }
    turn = hashlib.sha256(json.dumps(turnover, sort_keys=True).encode()).hexdigest()[
        :16
    ]
    attempt_key = key + ":turn:" + turn
    if repository.load_state(attempt_key):
        return
    session = _expected_bar(now, "1d").date().isoformat()
    blocked = (
        "basket_rules_changed_rescan_required"
        if scope.get("basket_policy_version") != basket_paper_plan.scope_version()
        or scope.get("universe") != "NIFTY 500"
        else "signal_expired"
        if session != scope["candle_at"]
        else "incomplete_scan_coverage"
        if run["evaluated"] / scope["count"] < MINIMUM_COVERAGE
        else "no_candidates"
        if not run["rows"]
        else None
    )
    if blocked:
        repository.claim_state(key, "basket_paper_receipt", {"status": blocked})
        return

    from scanner.paper_scope import NET_VOLUME_IDS

    is_netvol = scope.get("strategy_id", "tf_netvol_ema_rsi_pivot") in NET_VOLUME_IDS
    from scanner.positional_paper import risk_enabled

    blocked = (
        auto_entry.regime_gate.check(now)
        if risk_enabled() and getattr(auto_entry, "regime_gate", None) is not None
        else "nifty_50_completed_candles_unavailable"
        if risk_enabled()
        else nifty_regime_blocker(scanner, now)
        if is_netvol
        else None
    )
    if blocked:
        repository.claim_state(key, "basket_paper_receipt", {"status": blocked})
        return

    already_opened = set(previous.get("opened_symbols", []))
    candidates = sorted(
        [row for row in run["rows"] if row["symbol"] not in already_opened],
        key=lambda row: (
            priority(row.get("strategy_id")),
            -row["first_target_r"],
            row["symbol"],
        ),
    )
    if not candidates:
        return
    instruments = ["NSE:" + row["symbol"] for row in candidates]
    with paced_kite_scan():
        fresh, _ = quotes.prices_with_failures(instruments, now=now)
    eligible = []
    skipped = []

    mixed_regime = (
        nifty_regime_blocker(scanner, now)
        if not risk_enabled()
        and not is_netvol
        and any(row.get("strategy_id") in NET_VOLUME_IDS for row in candidates)
        else None
    )
    for row, instrument in zip(candidates, instruments, strict=True):
        quote = fresh.get(instrument)
        if quote is None:
            skipped.append(
                {"symbol": row["symbol"], "reasons": ["fresh_kite_quote_unavailable"]}
            )
            continue
        row_strategy = row.get("strategy_id") or row["signal_evidence"].get(
            "strategy_id", "tf_netvol_ema_rsi_pivot"
        )
        if row_strategy in NET_VOLUME_IDS and not is_netvol and not risk_enabled():
            reason = mixed_regime
            if reason:
                skipped.append({"symbol": row["symbol"], "reasons": [reason]})
                continue
        if (risk_enabled() or row_strategy in NET_VOLUME_IDS) and quote[
            "last_price"
        ] < MIN_PAPER_ENTRY:
            skipped.append(
                {"symbol": row["symbol"], "reasons": ["entry_below_100_inr"]}
            )
            continue
        try:
            plan = basket_paper_plan.plan_at_fill(
                {
                    "policy_version": basket_paper_plan.current_version(row_strategy),
                    "signal_evidence": row["signal_evidence"],
                },
                quote["last_price"],
            )
        except (KeyError, TypeError, ValueError):
            skipped.append(
                {
                    "symbol": row["symbol"],
                    "reasons": ["quote_has_no_valid_pivot_stop_or_target"],
                }
            )
            continue
        eligible.append(
            {
                "symbol": row["symbol"],
                "strategy_id": plan["strategy_id"],
                "strategy_name": __import__(
                    "scanner.strategy_registry", fromlist=["get_strategy"]
                ).get_strategy(plan["strategy_id"])["name"],
                "strategy_source": "strategy_basket",
                "source_scan_run_id": run["id"],
                "entry_bar_at": scope["candle_at"],
                "automation_quote_at": quote["timestamp"],
                "technical_mode": plan["mode"],
                "admission_mode": "basket_paper",
                "execution_eligible": True,
                "signal": {
                    "signal": "BUY",
                    "overall_score": 100,
                    "confidence": 100,
                    "entry": quote["last_price"],
                    "stoploss": plan["stoploss"],
                    "target2": plan["target2"],
                },
                "paper_plan": plan,
            }
        )
    if not guard(None) or not repository.claim_state(
        attempt_key, "basket_paper_receipt", {"status": "claimed"}
    ):
        return
    result = auto_entry.process_scan(
        {"outcome": "completed", "execution_top_picks": eligible},
        run_id=run["id"] + ":turn:" + turn,
        execute_requested=True,
        now=now,
        admission_guard=guard,
    )
    rejected = [
        {"symbol": item["symbol"], "reasons": item["reasons"]}
        for item in result["evaluations"]
        if not item["approved"]
    ]
    repository.save_state(
        attempt_key, "basket_paper_receipt", {"status": result["status"]}
    )
    all_opened = list(
        dict.fromkeys(
            [
                *previous.get("opened_symbols", []),
                *[item["symbol"] for item in result["opened"]],
            ]
        )
    )
    repository.save_state(
        key,
        "basket_paper_receipt",
        {
            "status": result["status"],
            "opened_count": len(all_opened),
            "opened_symbols": all_opened,
            "rejections": [*skipped, *rejected],
        },
    )
