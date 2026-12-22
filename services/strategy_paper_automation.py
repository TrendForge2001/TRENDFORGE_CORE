"""Operator-controlled, restart-conservative saved-strategy paper automation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
from collections.abc import Callable
from contextlib import nullcontext, suppress
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from config.scanner_capacity import MAX_SCAN_SYMBOLS, SCAN_BATCH_SIZE
from core.deployment_role import cloud_read_only, on_render
from providers.kite_paper_quotes import FreshKitePaperQuotes
from scanner import positional_paper, positional_risk
from scanner.approved_strategies import active as approved_active
from scanner.ema_pivot_setups import EMA_PIVOT_SETUPS
from scanner.multi_strategy_engine import CONFIRMATION_ONLY, requires_review
from scanner.netvol_ema_rsi_pivot import STRATEGY_ID as NETVOL_ID
from scanner.netvol_ema_rsi_pivot import STRATEGY_IDS as NETVOL_IDS
from scanner.strategy_registry import REGISTRY_VERSION, get_strategy, list_strategies
from scanner.strategy_scope import active_modes
from services import paper_research_policy as research
from services.cloud_workload_gate import paper_admission, register_paper
from services.paper_storage_setup import paper_storage_setup
from services.staged_paper_execution import StagedPaperExecution
from services.technical_trading_service import TechnicalTradingService
from services.trading_calendar import is_market_day

LOG = logging.getLogger("trendforge.paper.automation")


class StrategyPaperAutomation:
    CONFIG_KEY = "paper.automation.config.v1"
    TZ = ZoneInfo("Asia/Kolkata")

    def __init__(
        self,
        *,
        scanner: Any,
        bridge: Any,
        repository: Any,
        quote_provider: FreshKitePaperQuotes,
        paper_monitor: Any,
        strategy_monitor: Any,
        validation_getter: Callable[[], dict],
        validation_starter: Callable[..., dict],
        clock: Callable[[], datetime] | None = None,
    ):
        self.scanner, self.bridge, self.repository = scanner, bridge, repository
        self.quotes, self.paper_monitor = quote_provider, paper_monitor
        self.strategy_monitor = strategy_monitor
        self.paper = bridge.paper_auto_entry.paper_service
        self.validation_getter, self.validation_starter = (
            validation_getter,
            validation_starter,
        )
        self.clock = clock or (lambda: datetime.now(self.TZ))
        self._control = threading.RLock()
        self._run_lock = threading.Lock()
        self._enabled = False
        self._admission_mode = "validated"
        self._research_policy = None
        register_paper(self)
        self._generation = 0
        self._symbols: list[str] | None = None
        self._strategy_ids: list[str] | None = None
        self._assume_short_borrow = False
        self._universe = "NIFTY 500"
        self._stopping = False
        self._validation_attempted = False
        self._task: asyncio.Task | None = None
        self._trigger_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._phase = "off"
        self._last_error: str | None = None
        self._last_cycle: dict = {}
        self._validation_summary: dict = {"status": "not_checked"}
        self._last_exits: str | None = None
        self._last_checked_at: str | None = None
        self._persistence_error = False
        self._resume_required = False
        self._basket_stopped_at = None
        self._allowed_strategy_ids: tuple[str, ...] | None = None
        try:
            allowed = self._executable_strategy_ids()
            from scanner.paper_scope import all_enabled
            from scanner.positional_paper import enabled as positional_enabled

            self._net_volume_only = (
                allowed == NETVOL_IDS or all_enabled() or positional_enabled()
            )
            configured = os.getenv("TRENDFORGE_PAPER_STRATEGY_IDS")
            if configured is not None:
                self._allowed_strategy_ids = ()
                configured_ids = tuple(
                    dict.fromkeys(value.strip() for value in configured.split(","))
                )
                if not set(configured_ids).issubset(allowed):
                    # Only recognized retired deployment scopes can migrate.
                    if not configured_ids or any(
                        get_strategy(key).get("implementation_status")
                        not in {
                            "suspended_strategy",
                            "suspended_horizon",
                            "suspended_bearish",
                        }
                        for key in configured_ids
                    ):
                        raise ValueError("Invalid configured paper strategies")
                    configured_ids = (NETVOL_ID,)
                self._allowed_strategy_ids = configured_ids
                self._strategy_ids = list(configured_ids)
            saved = repository.load_state(self.CONFIG_KEY)
            config = saved.get("payload", {}) if isinstance(saved, dict) else {}
            self._resume_required = config.get("enabled") is True
            if config.get("basket_stopped_at"):
                self._basket_stopped_at = datetime.fromisoformat(
                    config["basket_stopped_at"]
                )
            self._admission_mode = config.get("admission_mode", "validated")
            if self._admission_mode not in {"validated", "research", "net_volume"}:
                raise ValueError("Invalid saved paper admission mode")
            self._research_policy = config.get("research_policy")
            restored_universe = config.get("universe", "NIFTY 500")
            restored_symbols = config.get("symbols")
            restored_ids = config.get("strategy_ids")
            if type(config.get("assume_short_borrow", False)) is not bool:
                raise ValueError("Invalid saved paper short assumption")
            self._assume_short_borrow = config.get("assume_short_borrow", False)
            if restored_universe not in {"NIFTY 100", "NIFTY 200", "NIFTY 500"}:
                raise ValueError("Invalid persisted paper universe")
            if restored_symbols is not None and (
                not isinstance(restored_symbols, list)
                or not 1 <= len(restored_symbols) <= MAX_SCAN_SYMBOLS
                or any(
                    not isinstance(symbol, str)
                    or not re.fullmatch(r"[A-Z0-9][A-Z0-9._&-]{0,29}", symbol)
                    or ".." in symbol
                    for symbol in restored_symbols
                )
            ):
                raise ValueError("Invalid persisted paper symbols")
            if restored_ids is not None and (
                not isinstance(restored_ids, list)
                or any(not isinstance(value, str) for value in restored_ids)
            ):
                raise ValueError("Invalid persisted paper strategies")
            # Retiring a catalog must not corrupt the saved book or revive old
            # entry scopes. Startup remains OFF until an explicit start.
            if self._net_volume_only and (
                (not restored_ids or not set(restored_ids).issubset(allowed))
                or self._admission_mode != "net_volume"
            ):
                restored_ids = [NETVOL_ID]
                restored_universe, restored_symbols = "NIFTY 500", None
                self._admission_mode, self._research_policy = "net_volume", None
            self._universe, self._symbols, self._strategy_ids = (
                restored_universe,
                restored_symbols,
                self._strategy_ids
                if self._allowed_strategy_ids is not None and not self._net_volume_only
                else restored_ids,
            )
        except Exception:
            self._persistence_error = True
        # Existing positions retain fresh-quote exits even after entries are OFF.
        self.paper_monitor.quote_provider = self.quotes
        self.strategy_monitor.quote_provider = self.quotes
        self.strategy_monitor.require_fresh_candles = True
        if (
            positional_paper.risk_enabled()
            and getattr(bridge.paper_auto_entry, "regime_gate", None) is None
        ):
            from services.positional_risk_gate import RegimeGate

            bridge.paper_auto_entry.regime_gate = RegimeGate(scanner)
        self.staged = StagedPaperExecution(
            bridge.paper_auto_entry, repository, quote_provider
        )

    @staticmethod
    def _executable_strategy_ids() -> set[str]:
        return {
            row["strategy_id"]
            for row in list_strategies()
            if row["paper_eligible"] and not requires_review(row["strategy_id"])
        }

    def _now(self) -> datetime:
        value = self.clock()
        return (
            value.replace(tzinfo=self.TZ)
            if value.tzinfo is None
            else value.astimezone(self.TZ)
        )

    @paper_admission
    def configure(
        self,
        enabled: bool,
        *,
        universe: str = "NIFTY 500",
        symbols: list[str] | None = None,
        strategy_ids: list[str] | None = None,
        assume_short_borrow: bool = False,
        confirm_render_executor: bool = False,
        expected_control_generation: int | None = None,
        admission_mode: str = "validated",
    ) -> dict:
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if admission_mode not in {"validated", "research", "net_volume"}:
            raise ValueError("Unknown paper admission mode")
        if type(assume_short_borrow) is not bool:
            raise ValueError("Paper short assumption must be a boolean")
        if enabled and cloud_read_only():
            raise ValueError(
                "Cloud workspace is read-only; start paper execution on the PC"
            )
        if enabled and on_render() and confirm_render_executor is not True:
            raise ValueError(
                "Confirm the PC executor is stopped and the Render book is intended"
            )
        with self._control:
            requested_generation = self._generation
            if (
                enabled
                and expected_control_generation is not None
                and expected_control_generation != requested_generation
            ):
                raise ValueError("A newer paper control command superseded this start")
        if enabled:
            if self._net_volume_only:
                from scanner.paper_scope import ALL_IDS, eligible_ids

                if strategy_ids is not None and (
                    not strategy_ids
                    or not set(strategy_ids).issubset(eligible_ids())
                    or (
                        len(strategy_ids) > 1
                        and set(strategy_ids)
                        != (
                            positional_paper.IDS
                            if positional_paper.enabled()
                            else ALL_IDS
                        )
                    )
                ):
                    raise ValueError(
                        "Choose one enabled strategy or the complete selected basket"
                    )
                if (
                    universe != "NIFTY 500"
                    or symbols is not None
                    or assume_short_borrow
                ):
                    raise ValueError(
                        "Net Volume paper execution requires "
                        "the full NIFTY 500 long-only scope"
                    )
                strategy_ids, admission_mode = (
                    strategy_ids
                    or (
                        sorted(eligible_ids())
                        if positional_paper.enabled()
                        else [NETVOL_ID]
                    ),
                    "net_volume",
                )
            if self._allowed_strategy_ids == ():
                raise ValueError("Configured paper strategy scope is invalid")
            if self._allowed_strategy_ids is not None:
                if strategy_ids is None:
                    strategy_ids = list(self._allowed_strategy_ids)
                elif not set(strategy_ids).issubset(self._allowed_strategy_ids):
                    raise ValueError(
                        "Requested paper strategies are outside the configured scope"
                    )
            if universe not in {"NIFTY 100", "NIFTY 200", "NIFTY 500"}:
                raise ValueError("Unsupported paper validation universe")
            if symbols is not None:
                symbols = list(
                    dict.fromkeys(str(symbol).strip().upper() for symbol in symbols)
                )
                if not 1 <= len(symbols) <= MAX_SCAN_SYMBOLS or any(
                    not re.fullmatch(r"[A-Z0-9][A-Z0-9._&-]{0,29}", symbol)
                    or ".." in symbol
                    for symbol in symbols
                ):
                    raise ValueError("Invalid paper target symbols")
                members = self.scanner.universe_provider.load(universe)
                if not set(symbols).issubset(
                    {row["symbol"] for row in members["members"]}
                ):
                    raise ValueError(
                        "Target stocks are outside the validated Nifty universe"
                    )
            if strategy_ids is not None:
                strategy_ids = list(dict.fromkeys(strategy_ids))
                executable = self._executable_strategy_ids()
                if not strategy_ids or not set(strategy_ids).issubset(executable):
                    raise ValueError("Paper strategy is retired or requires review")
        research_policy = None
        if enabled and admission_mode == "research":
            research_policy = research.create(
                self.bridge.paper_auto_entry,
                self.validation_getter(),
                universe=universe,
                symbols=symbols,
                strategy_ids=strategy_ids,
                now=self._now(),
            )
        # Same ordering as final fill admission: paper entry lock, then control.
        with getattr(self.paper, "_entry_lock", nullcontext()), self._control:
            if enabled and self._generation != requested_generation:
                raise ValueError("A newer paper control command superseded this start")
            if (
                enabled
                and self._enabled
                and (
                    universe != self._universe
                    or set(symbols or []) != set(self._symbols or [])
                    or set(strategy_ids or []) != set(self._strategy_ids or [])
                    or assume_short_borrow != self._assume_short_borrow
                    or admission_mode != self._admission_mode
                )
            ):
                raise ValueError("Stop paper automation before changing its targets")
            if not enabled:
                self._enabled = False
                self._generation += 1
                self._phase = "off"
                self._basket_stopped_at = self._now()
                try:
                    self.staged.cancel()
                except Exception:
                    self._persistence_error = True
            try:
                self.repository.save_state(
                    self.CONFIG_KEY,
                    "paper_automation_config",
                    {
                        "enabled": enabled,
                        "admission_mode": admission_mode
                        if enabled
                        else self._admission_mode,
                        "research_policy": research_policy
                        if enabled
                        else self._research_policy,
                        "universe": universe if enabled else self._universe,
                        "symbols": symbols if enabled else self._symbols,
                        "strategy_ids": strategy_ids if enabled else self._strategy_ids,
                        "assume_short_borrow": assume_short_borrow
                        if enabled
                        else self._assume_short_borrow,
                        "updated_at": self._now().isoformat(),
                        "basket_stopped_at": self._basket_stopped_at.isoformat()
                        if self._basket_stopped_at
                        else None,
                    },
                )
            except Exception:
                self._persistence_error = True
                if enabled:
                    raise RuntimeError(
                        "Automation settings could not be saved"
                    ) from None
            else:
                self._persistence_error = False
            if enabled:
                self._admission_mode, self._research_policy = (
                    admission_mode,
                    research_policy,
                )
                self._universe, self._symbols, self._strategy_ids = (
                    universe,
                    symbols,
                    strategy_ids,
                )
                self._generation += 1
                self._enabled = True
                self._assume_short_borrow = assume_short_borrow
                self._validation_attempted = False
                self._phase = "armed"
            self._resume_required = False
        return self.status()

    def _admit(self, generation: int, candidate: dict) -> bool:
        if self._blockers():
            return False
        with self._control:
            if not self._enabled or self._stopping or generation != self._generation:
                return False
            if (
                self._symbols is not None
                and candidate.get("symbol") not in self._symbols
            ):
                return False
            if (
                self._strategy_ids is not None
                and candidate.get("strategy_id") not in self._strategy_ids
            ):
                return False
            if self._admission_mode == "research" and (
                not research.current(
                    self._research_policy,
                    self.bridge.paper_auto_entry,
                    self.validation_getter(),
                )
                or candidate.get("admission_mode") != "research"
                or candidate.get("research_policy_id")
                != self._research_policy["policy_id"]
                or not research.admits(
                    self._research_policy,
                    strategy_id=candidate.get("strategy_id"),
                    mode=candidate.get("technical_mode"),
                    universe=self._universe,
                    symbol=candidate.get("symbol"),
                )
            ):
                return False
        now = self._now()
        if not is_market_day(now) or not time(9, 30) <= now.time() < time(14, 45):
            return False
        try:
            if candidate.get("strategy_id") in EMA_PIVOT_SETUPS and not approved_active(
                candidate.get("strategy_id")
            ):
                latest = self.validation_getter()
                if latest.get("run_id") != candidate.get(
                    "validation_run_id"
                ) or not self.staged.eligible(
                    latest,
                    candidate["strategy_id"],
                    candidate["technical_mode"],
                    self._universe,
                ):
                    return False
            frame = pd.DataFrame(index=pd.DatetimeIndex([candidate["entry_bar_at"]]))
            if TechnicalTradingService._execution_block_reason(
                frame,
                mode=candidate["technical_mode"],
                now=now,
            ):
                return False
            stamp = datetime.fromisoformat(candidate["automation_quote_at"])
            return -5 <= (now - stamp).total_seconds() <= self.quotes.max_age_seconds
        except (KeyError, TypeError, ValueError):
            return False

    def _live_candidate(self, candidate: dict) -> dict:
        now = self._now()
        frame = pd.DataFrame(index=pd.DatetimeIndex([candidate.get("entry_bar_at")]))
        reason = TechnicalTradingService._execution_block_reason(
            frame,
            mode=candidate["technical_mode"],
            now=now,
        )
        if reason:
            raise ValueError("A current completed candle is required")
        from scanner.approved_strategies import BEARISH

        if (
            approved_active(candidate.get("strategy_id"))
            and candidate["strategy_id"] in BEARISH
            and not self._assume_short_borrow
        ):
            raise ValueError("Enable the intraday paper short availability assumption")
        instrument = "NSE:" + candidate["symbol"]
        quote = self.quotes.prices([instrument], now=now)[instrument]
        if approved_active(candidate.get("strategy_id")):
            from services.approved_paper_plan import from_signal

            plan = from_signal(
                candidate["strategy_id"],
                candidate.get("paper_plan"),
                quote["last_price"],
            )
            candidate["paper_plan"] = plan
            candidate["signal"] = {
                **candidate["signal"],
                "stoploss": plan["stoploss"],
                "target2": plan.get("target2") or 0.0,
            }
        candidate["signal"] = {**candidate["signal"], "entry": quote["last_price"]}
        engines = dict(candidate.get("engines") or {})
        risk = dict(engines.get("Risk Engine") or {})
        risk["metrics"] = {**risk.get("metrics", {}), "entry": quote["last_price"]}
        candidate["engines"] = {**engines, "Risk Engine": risk}
        candidate["automation_quote_at"] = quote["timestamp"]
        return candidate

    def _blockers(self) -> list[str]:
        health = self.paper.health()
        blockers = []
        if health.get("enabled") is not True:
            blockers.append("paper_trading_disabled")
        if health.get("kill_switch") is not False:
            blockers.append("paper_kill_switch_active")
        policy = health.get("entry_storage_policy") or {}
        if (
            policy.get("entry_allowed") is not True
            or policy.get("mode") != "durable"
            or policy.get("verified_persistent") is not True
        ):
            blockers.append(str(policy.get("reason") or "verified_storage_required"))
        if health.get("can_open_new_positions") is not True:
            blockers.append("paper_runtime_not_ready")
        if self.bridge.paper_auto_entry.enabled is not True:
            blockers.append("paper_auto_entry_disabled")
        account = self.bridge.paper_auto_entry
        if callable(getattr(account, "account_entry_limits", None)):
            try:
                blockers.extend(account.account_entry_limits(self._now())["reasons"])
            except Exception:
                blockers.append("paper_account_limits_unavailable")
        monitor_health = getattr(self.paper_monitor, "health", None)
        if callable(monitor_health):
            monitor = monitor_health()
            if monitor.get("enabled") is not True or monitor.get("running") is not True:
                blockers.append("paper_quote_monitor_not_running")
            elif monitor.get("last_error"):
                blockers.append("paper_quote_monitor_error")
        if self._persistence_error:
            blockers.append("automation_settings_unavailable")
        return blockers

    def status(self) -> dict:
        with self._control:
            enabled, phase = self._enabled, self._phase
            generation = self._generation
            admission_mode, research_policy = (
                self._admission_mode,
                self._research_policy,
            )
            universe, symbols, strategy_ids = (
                self._universe,
                self._symbols,
                self._strategy_ids,
            )
        from services import basket_paper_handoff

        blockers = self._blockers()
        basket_handoff = (
            basket_paper_handoff.status(self.repository, self._basket_stopped_at)
            if basket_paper_handoff.enabled()
            else None
        )
        research_start = None
        research_current = False
        if admission_mode == "research":
            validation = self.validation_getter()
            research_current = research.current(
                research_policy, self.bridge.paper_auto_entry, validation
            )
            if not enabled:
                progress = validation.get("progress") or {}
                research_start = {
                    "status": validation.get("status") or "not_started",
                    "processed": progress.get("processed_symbol_modes"),
                    "total": progress.get("total_symbol_modes"),
                    "blocker": None,
                }
                try:
                    research.require_evidence(
                        self.bridge.paper_auto_entry, validation, universe
                    )
                except research.ResearchStartBlocked as exc:
                    research_start["blocker"] = str(exc)
        return {
            "enabled": enabled,
            "admission_mode": admission_mode,
            "historical_qualification_required": admission_mode == "validated",
            "research_policy": research_policy,
            "research_policy_current": research_current,
            "research_start": research_start,
            "basket_handoff": basket_handoff,
            "control_generation": generation,
            "phase": "blocked" if enabled and blockers else phase,
            "blockers": blockers,
            "storage_setup": paper_storage_setup(),
            "busy": self._run_lock.locked(),
            "worker_running": self._task is not None and not self._task.done(),
            "resume_required": self._resume_required,
            "settings_saved": not self._persistence_error,
            "universe": universe,
            "target_symbols": list(symbols) if symbols is not None else None,
            "target_strategy_ids": list(strategy_ids)
            if strategy_ids is not None
            else None,
            "allowed_strategy_ids": list(self._allowed_strategy_ids)
            if self._allowed_strategy_ids is not None
            else None,
            "poll_seconds": 15,
            "max_target_symbols": MAX_SCAN_SYMBOLS,
            "scan_batch_size": SCAN_BATCH_SIZE,
            "scanner_progress": self.scanner.status().get("progress", {})
            if callable(getattr(self.scanner, "status", None))
            else {},
            "last_checked_at": self._last_checked_at,
            "last_error": self._last_error,
            "last_cycle": self._last_cycle,
            "staged_execution": self.staged.last_result,
            "trigger_worker_running": self._trigger_task is not None
            and not self._trigger_task.done(),
            "pending_triggers": list(self.staged.pending.values()),
            "assume_short_borrow": self._assume_short_borrow,
            "validation": self._validation_summary,
            "strategies": [
                {
                    "strategy_id": row["strategy_id"],
                    "name": row["name"],
                    "modes": row["modes"],
                    "direction": row.get("direction", "LONG"),
                    "paper_eligible": row["paper_eligible"]
                    and (
                        self._allowed_strategy_ids is None
                        or row["strategy_id"] in self._allowed_strategy_ids
                    ),
                    "execution_profile": positional_paper.PROFILES.get(
                        row["strategy_id"]
                    ),
                    "entry_policy": "owner_selected_positional_paper"
                    if positional_paper.enabled()
                    else "net_volume_basket_quote_admission"
                    if self._net_volume_only
                    else "validated_next_candle_paper_trigger"
                    if row.get("family") == "ema_pivot_research"
                    else "review_required"
                    if requires_review(row["strategy_id"])
                    else "confirmation_only"
                    if row["strategy_id"] in CONFIRMATION_ONLY
                    else "validation_and_risk_required",
                }
                for row in list_strategies()
            ],
            "risk_controls": (
                positional_risk.controls() if positional_paper.risk_enabled() else None
            ),
            "paper_only": True,
            "broker_orders_allowed": False,
            "portfolio_policy": "shared_capital_one_position_per_symbol",
            "account_policy": self.bridge.paper_auto_entry.health()
            if callable(getattr(self.bridge.paper_auto_entry, "health", None))
            else {},
        }

    def tick(self) -> dict:
        if not self._run_lock.acquire(blocking=False):
            return {"status": "busy"}
        try:
            now = self._now()
            self._last_checked_at = now.isoformat()
            snapshot = self.paper.runtime.snapshot()
            strategy_positions = any(
                row.get("strategy_id") for row in snapshot["positions"]
            )
            if (
                strategy_positions
                and is_market_day(now)
                and time(9, 15) <= now.time() <= time(15, 30)
            ):
                self.paper_monitor.tick(now=now)
                slot = now.strftime("%Y%m%d%H") + str(now.minute // 15)
                if slot != self._last_exits:
                    self.strategy_monitor.tick(now=now, force=True)
                    self._last_exits = slot
            with self._control:
                enabled, generation = self._enabled, self._generation
                universe = self._universe
                target_symbols = (
                    list(self._symbols) if self._symbols is not None else None
                )
                target_ids = (
                    list(self._strategy_ids) if self._strategy_ids is not None else None
                )
            if not enabled or self._stopping:
                return {"status": "off", "monitoring_existing": strategy_positions}
            if self._blockers():
                if self.staged.pending:
                    self.staged.cancel()
                self._phase = "blocked"
                return {"status": "blocked", "blockers": self._blockers()}
            if not is_market_day(now) or not time(9, 30) <= now.time() < time(14, 45):
                self._phase = "waiting_for_market"
                return {"status": self._phase}
            if self._admission_mode == "net_volume":
                self._queue_net_volume()
                self._phase = (
                    "monitoring_all_strategies"
                    if target_ids and len(target_ids) > 1
                    else "monitoring_net_volume"
                )
                return {"status": self._phase}
            validation = self.validation_getter()
            if self._admission_mode == "research" and not research.current(
                self._research_policy, self.bridge.paper_auto_entry, validation
            ):
                self._phase = "blocked"
                return {
                    "status": "blocked",
                    "blockers": ["research_policy_no_longer_current"],
                }
            request = validation.get("request") or {}
            covers_catalog = (
                validation.get("registry_version") == REGISTRY_VERSION
                and request.get("source") == "all"
                and universe in request.get("universes", [])
                and set(request.get("modes", [])) >= set(active_modes())
                and not request.get("limit")
                and not request.get("strategy_ids")
                and bool(validation.get("run_id"))
            )
            if any(approved_active(row["strategy_id"]) for row in list_strategies()):
                policy_health = self.bridge.paper_auto_entry.health()
                policy_hash = policy_health.get("admission_policy_hash")
                covers_catalog = (
                    covers_catalog
                    and bool(policy_hash)
                    and validation.get("admission_policy_hash") == policy_hash
                )
            progress = validation.get("progress") or {}
            self._validation_summary = {
                "status": validation.get("status", "not_started"),
                "worker_alive": validation.get("worker_alive") is True,
                "run_id": validation.get("run_id"),
                "covers_current_catalog_and_universe": covers_catalog,
                "progress": {
                    key: progress[key]
                    for key in (
                        "phase",
                        "progress_pct",
                        "processed_symbols",
                        "total_symbols",
                    )
                    if key in progress
                },
            }
            if validation.get("status") != "completed" or not covers_catalog:
                if self.staged.pending:
                    self.staged.cancel()
                self._phase = "validating_strategies"
                if (
                    validation.get("status") not in {"running", "starting"}
                    and not self._validation_attempted
                ):
                    self._validation_attempted = True
                    if universe == "NIFTY 100":
                        self.validation_starter()
                    else:
                        self.validation_starter(universe=universe)
                return {"status": self._phase}
            scope = None
            if (
                target_symbols is not None
                or target_ids is not None
                or universe != "NIFTY 100"
            ):
                scope = hashlib.sha256(
                    json.dumps(
                        [
                            universe,
                            sorted(target_symbols or []),
                            sorted(target_ids or []),
                            self._research_policy["policy_id"]
                            if self._admission_mode == "research"
                            else "validated",
                        ]
                    ).encode()
                ).hexdigest()[:12]
            outcomes = []
            scans = []
            for mode in active_modes():
                with self._control:
                    if (
                        not self._enabled
                        or self._generation != generation
                        or self._stopping
                    ):
                        break
                definitions = [
                    row
                    for row in list_strategies(mode=mode)
                    if target_ids is None or row["strategy_id"] in target_ids
                ]
                active_ids = [
                    row["strategy_id"]
                    for row in definitions
                    if row["paper_eligible"]
                    and not requires_review(row["strategy_id"])
                    and (
                        self._admission_mode != "research"
                        or research.admits(
                            self._research_policy,
                            strategy_id=row["strategy_id"],
                            mode=mode,
                            universe=universe,
                        )
                    )
                ]
                outcomes.extend(
                    {
                        "strategy_id": row["strategy_id"],
                        "mode": mode,
                        "status": "blocked",
                        "blockers": [
                            "research_buy_only_scope"
                            if self._admission_mode == "research"
                            and row.get("direction") == "SHORT"
                            else "research_not_paper_enabled"
                            if row.get("family") == "ema_pivot_research"
                            else "strategy_rules_review_required"
                        ],
                    }
                    for row in definitions
                    if row["strategy_id"] not in active_ids
                )
                if not active_ids:
                    continue
                due = now.strftime("%Y%m%d")
                if mode == "intraday":
                    due += f"T{now.hour:02d}{(now.minute // 15) * 15:02d}"
                run_id = f"auto:{mode}:{due}" + (f":{scope}" if scope else "")
                if not self.repository.claim_execution(
                    scan_run_id=run_id,
                    validation_run_id=validation["run_id"],
                    strategy_id=f"automation_{mode}",
                    payload={"paper_only": True},
                ):
                    continue
                self._phase = f"scanning_{mode}"
                scan_options = {}
                if target_symbols is not None:
                    scan_options["target_symbols"] = target_symbols
                if target_ids is not None:
                    scan_options["strategy_ids"] = active_ids
                scan = self.scanner.scan(
                    **scan_options,
                    universe=universe,
                    mode=mode,
                    source="all",
                    top_n=MAX_SCAN_SYMBOLS,
                    run_id=run_id,
                    now=self._now(),
                )
                scans.append(
                    {
                        "mode": mode,
                        "scan_run_id": run_id,
                        "status": scan.get("status"),
                        "requested_symbols": scan.get("requested_symbols"),
                        "completed_symbols": scan.get("completed_symbols"),
                        "error_symbols": scan.get("error_symbols"),
                        "candidate_symbols": scan.get("candidate_symbols"),
                    }
                )
                staged_ids = [
                    key
                    for key in active_ids
                    if key in EMA_PIVOT_SETUPS and not approved_active(key)
                ]
                if staged_ids:
                    # Stop may arrive while the network scan is still running.
                    # Serialize arming with control changes so a late scan cannot
                    # resurrect pending entries after Stop has cancelled them.
                    with self._control:
                        if (
                            not self._enabled
                            or self._generation != generation
                            or self._stopping
                        ):
                            break
                        outcomes.extend(
                            self.staged.arm(
                                scan,
                                validation,
                                staged_ids,
                                short_borrow_assumed=self._assume_short_borrow,
                                now=self._now(),
                            )
                        )
                    triggered = self._poll_pending()
                    if triggered.get("opened_count"):
                        outcomes.append(
                            {
                                "strategy_id": "staged_entry_triggers",
                                "status": "opened",
                                "opened_count": triggered["opened_count"],
                            }
                        )
                for strategy_id in scan.get("strategy_ids", []):
                    if strategy_id not in active_ids:
                        continue
                    if strategy_id in EMA_PIVOT_SETUPS and not approved_active(
                        strategy_id
                    ):
                        continue
                    with self._control:
                        if (
                            not self._enabled
                            or self._generation != generation
                            or self._stopping
                        ):
                            break
                    if mode not in self.bridge.SUPPORTED_MODES:
                        outcomes.append(
                            {
                                "strategy_id": strategy_id,
                                "mode": mode,
                                "status": "blocked",
                                "blockers": ["paper_mode_not_supported"],
                            }
                        )
                        continue
                    response = self.bridge.execute(
                        strategy_id=strategy_id,
                        scan_run_id=run_id,
                        validation_run_id=validation["run_id"],
                        validation_status=validation,
                        now=self._now(),
                        admission_guard=lambda candidate: self._admit(
                            generation, candidate
                        ),
                        candidate_transform=self._live_candidate,
                        **(
                            {"research_policy": self._research_policy}
                            if self._admission_mode == "research"
                            else {}
                        ),
                    )
                    paper = response.get("paper_result") or {}
                    summary = next(
                        (
                            row
                            for row in scan.get("strategy_summary", [])
                            if row.get("strategy_id") == strategy_id
                        ),
                        {},
                    )
                    preview_rejections = [
                        row.get("r67_2_reasons", [])
                        for row in response.get("candidates", [])
                        if row.get("r67_2_approved") is not True
                    ]
                    outcomes.append(
                        {
                            "strategy_id": strategy_id,
                            "mode": mode,
                            "status": response.get("status"),
                            "blockers": response.get("blockers", []),
                            "scanner_matches": summary.get("sell")
                            if get_strategy(strategy_id).get("direction") == "SHORT"
                            else summary.get("buy"),
                            "candidate_count": response.get("candidate_count", 0),
                            "risk_approved_count": response.get(
                                "r67_2_approved_count", 0
                            ),
                            "opened_count": paper.get("opened_count", 0),
                            "rejections": preview_rejections
                            + [
                                row.get("reasons", [])
                                for row in paper.get("evaluations", [])
                                if row.get("approved") is not True
                            ],
                        }
                    )
            if self.staged.pending:
                triggered = self._poll_pending()
                if triggered.get("opened_count"):
                    outcomes.append(
                        {
                            "strategy_id": "staged_entry_triggers",
                            "status": "opened",
                            "opened_count": triggered["opened_count"],
                        }
                    )
            # Idle 15-second polls must not replace actual execution evidence
            # with the review-only positional rows added above.
            if scans or any(row.get("opened_count") for row in outcomes):
                opened = sum(row.get("opened_count", 0) for row in outcomes)
                rejected = any(
                    (row.get("blockers") or row.get("rejections"))
                    and row.get("blockers")
                    not in (
                        ["strategy_rules_review_required"],
                        ["research_not_paper_enabled"],
                        ["research_buy_only_scope"],
                    )
                    for row in outcomes
                )
                self._last_cycle = {
                    "checked_at": self._now().isoformat(),
                    "admission_mode": self._admission_mode,
                    "universe": universe,
                    "entry_status": "opened"
                    if opened
                    else "blocked"
                    if rejected
                    else "no_entry_signals",
                    "opened_count": opened,
                    "scans": scans,
                    "strategies": outcomes,
                }
                LOG.warning(
                    "paper_automation_cycle %s",
                    json.dumps(
                        {
                            "admission_mode": self._admission_mode,
                            "entry_status": self._last_cycle["entry_status"],
                            "opened_count": opened,
                            "scans": scans,
                            "strategies": outcomes,
                            "broker_orders_created": 0,
                        },
                        sort_keys=True,
                    ),
                )
                self._last_error = None
            self._phase = (
                "error"
                if self._enabled and self._last_error
                else "watching_market"
                if self._enabled
                else "off"
            )
            return {"status": self._phase, **self._last_cycle}
        except Exception:
            self._last_error = (
                "Automation cycle unavailable; inspect server health "
                "and saved strategy validation."
            )
            self._phase = "error" if self._enabled else "off"
            return {"status": self._phase, "error": self._last_error}
        finally:
            self._run_lock.release()

    def _poll_pending(self):
        with self._control:
            enabled, generation = self._enabled, self._generation
        now = self._now()
        if not enabled or self._stopping or not self.staged.pending:
            return {"status": "off_or_idle", "opened_count": 0}
        if self._blockers():
            self.staged.cancel()
            return {"status": "blocked", "opened_count": 0}
        if not is_market_day(now) or not time(9, 30) <= now.time() < time(14, 45):
            return {"status": "waiting_for_market", "opened_count": 0}
        return self.staged.process(
            now=now,
            validation=self.validation_getter(),
            admission_guard=lambda candidate: self._admit(generation, candidate),
        )

    def _queue_net_volume(self):
        from uuid import NAMESPACE_URL, uuid5

        from services.basket_paper_plan import scope_version

        VERSION = scope_version()
        from services.ema_pivot_basket import saved_basket
        from services.streak_scans import _expected_bar

        worker = getattr(self, "basket_worker", None)
        if worker is None:
            raise RuntimeError("Net Volume background scanner is unavailable")
        selected_id = (
            self._strategy_ids[0]
            if self._strategy_ids is not None and len(self._strategy_ids) == 1
            else "all"
            if self._strategy_ids and len(self._strategy_ids) > 1
            else NETVOL_ID
        )
        session = _expected_bar(self._now(), "1d").date().isoformat()
        saved = saved_basket(self.repository.db).get("paper")
        if (
            saved
            and saved["scope"].get("candle_at") == session
            and saved["scope"].get("basket_policy_version") == VERSION
            and saved["scope"].get("strategy_id", NETVOL_ID) == selected_id
            and saved["scope"].get("universe") == "NIFTY 500"
            and (
                self._basket_stopped_at is None
                or datetime.fromisoformat(saved["scope"]["paper_requested_at"])
                > self._basket_stopped_at
            )
        ):
            return
        state = worker.status()
        if state.get("status") in {"queued", "running"} or (
            state.get("status") == "paused"
            and state.get("scope", {}).get("basket_policy_version") == VERSION
            and state.get("scope", {}).get("universe") == "NIFTY 500"
        ):
            return
        request_id = uuid5(
            NAMESPACE_URL,
            f"trendforge:net-volume:NIFTY500:{session}:{VERSION}:{selected_id}:{self._basket_stopped_at}",
        )
        worker.queue(request_id, True, selected_id)

    def _poll_basket(self):
        from services import basket_paper_handoff

        if not basket_paper_handoff.enabled():
            return
        with self._control:
            if not self._enabled or self._stopping:
                return
            generation, stopped_at = self._generation, self._basket_stopped_at
        if self._blockers():
            return

        def guard(candidate):
            now = self._now()
            with self._control:
                if (
                    not self._enabled
                    or self._stopping
                    or self._generation != generation
                ):
                    return False
            if self._admission_mode == "research" and not research.current(
                self._research_policy,
                self.bridge.paper_auto_entry,
                self.validation_getter(),
            ):
                return False
            if not is_market_day(now) or not time(9, 30) <= now.time() < time(14, 45):
                return False
            if candidate is None:
                return True
            from services.streak_scans import _expected_bar

            age = (
                now - datetime.fromisoformat(candidate["automation_quote_at"])
            ).total_seconds()
            return (
                candidate.get("strategy_id") in (self._strategy_ids or [NETVOL_ID])
                and -5 <= age <= self.quotes.max_age_seconds
                and candidate["entry_bar_at"]
                == _expected_bar(now, "1d").date().isoformat()
            )

        if guard(None):
            basket_paper_handoff.deliver(
                self.repository,
                self.bridge.paper_auto_entry,
                self.quotes,
                now=self._now(),
                stopped_at=stopped_at,
                guard=guard,
                scanner=self.scanner,
            )

    async def _trigger_loop(self):
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self._poll_pending)
            except Exception:
                self.staged.last_result = {
                    "status": "error",
                    "opened_count": 0,
                    "pending_count": len(self.staged.pending),
                    "events": [{"status": "trigger_poll_unavailable"}],
                }
            try:
                await asyncio.to_thread(self._poll_basket)
            except Exception:
                LOG.warning("basket_paper_handoff_unavailable")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=15)

    async def _loop(self) -> None:
        while not self._stop.is_set():
            await asyncio.to_thread(self.tick)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=15)

    async def start(self) -> bool:
        if self._task is not None and not self._task.done():
            return False
        self._stopping = False
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(
            self._loop(), name="saved-strategy-paper-automation"
        )
        self._trigger_task = asyncio.create_task(
            self._trigger_loop(), name="paper-next-candle-triggers"
        )
        return True

    async def stop(self) -> bool:
        with getattr(self.paper, "_entry_lock", nullcontext()), self._control:
            self._stopping = True
            self._stop.set()
        if self._task is None:
            return True
        try:
            tasks = [
                task for task in (self._task, self._trigger_task) if task is not None
            ]
            await asyncio.wait_for(asyncio.shield(asyncio.gather(*tasks)), timeout=5)
        except TimeoutError:
            return False
        return True
