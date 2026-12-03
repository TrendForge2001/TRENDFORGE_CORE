"""R70.2 Windows local runtime. Fail-closed observer: no orders or automatic scans.

The runtime owns no web endpoints, does not log credentials and does not modify
Render configuration.  Kite session checks and bounded scans require explicit
CLI actions.
"""

from __future__ import annotations

from core.local_runtime import paths, preflight, exclusive_lock

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import time


IST = timezone(timedelta(hours=5, minutes=30), "IST")


def verify_kite_session() -> dict:
    """Only called on explicit --kite-check; performs a real authenticated API call."""
    key = os.getenv("KITE_API_KEY")
    token = os.getenv("KITE_ACCESS_TOKEN")
    if not key or not token:
        return {
            "status": "not_authenticated",
            "reason": "kite_key_or_access_token_missing",
        }
    try:
        from providers.kite_rest_client import KiteRESTClient as KiteConnect

        kite = KiteConnect(api_key=key)
        kite.set_access_token(token)
        profile = kite.profile()
        if not isinstance(profile, dict):
            return {"status": "failed", "reason": "unexpected_profile_response"}
        return {"status": "authenticated", "source": "kite_profile"}
    except Exception as exc:
        # Do not place potentially sensitive exception text in logs.
        return {"status": "failed", "reason": type(exc).__name__}


def write_status(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def stop(root: str | None = None, db: str | None = None) -> dict:
    location, _ = paths(root, db)
    if not (location / "logs" / "local_engine.lock").exists():
        return {"status": "not_started"}
    marker = location / "logs" / "local_engine.stop"
    write_status(marker, {"requested_at_utc": datetime.now(timezone.utc).isoformat()})
    return {"status": "stop_requested"}


def run(interval: int = 60, *, now=None, sleep=time.sleep) -> dict:
    """Observer process. Never starts API, scheduler, scanner or order engine."""
    health = preflight()
    if health["status"] != "ready":
        return health
    root, _ = paths()
    logs = root / "logs"
    status_path = logs / "local_engine_status.json"
    stop_path = logs / "local_engine.stop"
    with exclusive_lock(logs / "local_engine.lock"):
        stop_path.unlink(missing_ok=True)  # stale signal from an earlier session
        while True:
            current = (now() if now else datetime.now(IST)).astimezone(IST)
            if stop_path.exists():
                status = "stopped"
            elif current.weekday() >= 5:
                status = "non_trading_weekend"
            elif current.hour >= 16:
                status = "market_day_window_complete"
            else:
                status = "observing"
            payload = {
                "status": status,
                "time_ist": current.isoformat(),
                "mode": "observe_only",
                "market_calendar": "not_verified",
                "kite_session": "not_checked",
                "automatic_scanning_enabled": False,
                "paper_orders_enabled": False,
                "live_orders_enabled": False,
                "database_status": "ready",
            }
            write_status(status_path, payload)
            if status != "observing":
                stop_path.unlink(missing_ok=True)
                return payload
            sleep(interval)


def scan_once(max_symbols: int = 25) -> dict:
    """Manually invoked, bounded NIFTY 500 technical scan; never places orders."""
    if max_symbols < 1 or max_symbols > 25:
        return {"status": "blocked", "reason": "max_symbols_must_be_1_to_25"}
    ready = preflight()
    if ready["status"] != "ready":
        return ready
    kite = verify_kite_session()
    if kite["status"] != "authenticated":
        return {"status": "blocked", "reason": "kite_session_unverified", "kite": kite}
    try:
        from core.application_factory import build_application_factory

        application = build_application_factory()
        universe = application.nifty500_universe()
        members = universe.ensure_loaded()
        symbols = [member.symbol for member in members][:max_symbols]
        if not symbols:
            return {"status": "blocked", "reason": "empty_universe"}
        result = application.scanner_service().scan_universe(
            symbols,
            period="6mo",
            interval="1d",
            capital=0.0,
            top_n=10,
            batch_size=min(10, len(symbols)),
            scan_time_budget_seconds=120.0,
            batch_time_budget_seconds=60.0,
        )
        return {
            "status": "completed" if isinstance(result, dict) else "degraded",
            "mode": "manual_read_only_scan",
            "requested": len(symbols),
            "completed": result.get("completed_symbols")
            if isinstance(result, dict)
            else None,
            "errors": result.get("error_symbols") if isinstance(result, dict) else None,
            "live_orders_enabled": False,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "reason": type(exc).__name__,
            "mode": "manual_read_only_scan",
            "live_orders_enabled": False,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrendForge R70.2 PC runtime")
    parser.add_argument(
        "command", choices=("preflight", "run", "stop", "kite-check", "scan-once")
    )
    parser.add_argument("--root", default=None)
    parser.add_argument("--db", default=None)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--max-symbols", type=int, default=25)
    args = parser.parse_args(argv)

    if args.command == "preflight":
        result = preflight(args.root, args.db)
    elif args.command == "kite-check":
        result = preflight(args.root, args.db)
        if result["status"] == "ready":
            result["kite"] = verify_kite_session()
            if result["kite"]["status"] != "authenticated":
                result["status"] = "blocked"
    elif args.command == "scan-once":
        result = scan_once(max_symbols=args.max_symbols)
    elif args.command == "stop":
        try:
            result = stop(args.root, args.db)
        except ValueError as exc:
            result = {"status": "blocked", "reason": str(exc)}
    else:
        if args.interval < 10 or args.interval > 900:
            parser.error("--interval must be from 10 to 900 seconds")
        result = run(interval=args.interval)
    print(json.dumps(result, indent=2))
    return 1 if result["status"] in {"blocked", "failed", "degraded"} else 0


if __name__ == "__main__":
    sys.exit(main())
