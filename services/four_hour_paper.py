"""Paper-only execution of the completed opening-block breakout."""

from datetime import datetime, time

from providers.kite_scan_pacing import paced_kite_scan
from scanner.four_hour_volume import STRATEGY_ID, next_candle_plan
from services.trading_calendar import is_market_day
from services.volume_breakout_scan import run_volume_scan

NAME = "Four-hour Net Volume Breakout"
ENTRY_END = time(14, 45)


def in_window(now):
    return is_market_day(now) and time(13, 15) <= now.time() < ENTRY_END


def run(automation, generation, now):
    if not in_window(now):
        return {"status": "waiting_for_four_hour_close"}
    key = f"paper.four_hour_volume:{now.date()}"
    repository = automation.repository
    if repository.load_state(key):
        return {"status": "four_hour_session_processed"}
    from api.workbench_router import _stock_list_catalog

    symbols = list(
        dict.fromkeys(
            row["symbol"] for row in _stock_list_catalog().load("NIFTY 50")["members"]
        )
    )
    if len(symbols) != 50:
        return {"status": "nifty_50_membership_unavailable"}

    def guard(candidate=None):
        at = automation._now()
        with automation._control:
            enabled = (
                automation._enabled
                and not automation._stopping
                and automation._generation == generation
                and automation._strategy_ids == [STRATEGY_ID]
            )
        if not enabled or not in_window(at) or at.date() != now.date():
            return False
        if candidate is None:
            return not automation._blockers()
        stamp = datetime.fromisoformat(candidate["automation_quote_at"])
        return (
            -5 <= (at - stamp).total_seconds() <= automation.quotes.max_age_seconds
            and not automation._blockers()
        )

    with paced_kite_scan():
        scan = run_volume_scan(
            {"id": STRATEGY_ID, "volumeMultiple": 2},
            symbols,
            automation.scanner,
            now=now,
            include_signal=True,
        )
        candidates = [row for row in scan["rows"] if row["status"] == "match"]
        unavailable = sum(row["status"] == "unavailable" for row in scan["rows"])
        if unavailable > 5:
            return {
                "status": "four_hour_candle_coverage_incomplete",
                "unavailable": unavailable,
            }
        if not guard():
            return {"status": "four_hour_entry_window_closed"}
        fresh, _ = (
            automation.quotes.prices_with_failures(
                ["NSE:" + row["symbol"] for row in candidates], now=automation._now()
            )
            if candidates
            else ({}, {})
        )
    entries = []
    for row in sorted(candidates, key=lambda row: (-row["metric"], row["symbol"])):
        quote = fresh.get("NSE:" + row["symbol"])
        if not quote:
            continue
        plan = next_candle_plan(row["signal"], quote["last_price"], automation._now())
        if plan:
            entries.append(
                {
                    "symbol": row["symbol"],
                    "strategy_id": STRATEGY_ID,
                    "strategy_name": NAME,
                    "strategy_source": "four_hour_volume",
                    "technical_mode": "swing",
                    "execution_eligible": True,
                    "entry_bar_at": row["signal"]["signal_at"],
                    "automation_quote_at": quote["timestamp"],
                    "signal": {
                        "signal": "BUY",
                        "overall_score": 100,
                        "confidence": 100,
                        **plan,
                    },
                }
            )
    if candidates and not fresh:
        return {"status": "four_hour_fresh_quotes_unavailable"}
    if not guard() or not repository.claim_state(
        key, "four_hour_volume", {"status": "claimed"}
    ):
        return {"status": "four_hour_entry_not_claimed"}
    result = automation.bridge.paper_auto_entry.process_scan(
        {"outcome": "completed", "execution_top_picks": entries},
        run_id=key,
        execute_requested=True,
        now=automation._now(),
        admission_guard=guard,
    )
    summary = {
        "status": "four_hour_session_processed",
        "matches": len(candidates),
        "eligible": len(entries),
        "opened": len(result["opened"]),
        "unavailable": unavailable,
    }
    repository.save_state(key, "four_hour_volume", summary)
    return summary
