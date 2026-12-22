"""Canonical paper-trading service with fail-closed production controls."""

from __future__ import annotations

import logging
import math
import os
import threading
from contextlib import nullcontext
from datetime import datetime
from typing import Any
from uuid import uuid4

from core.deployment_role import cloud_read_only
from core.paper_storage_policy import paper_entry_storage_policy
from services.paper_trading_runtime import PaperTradingRuntime

_LOG = logging.getLogger("trendforge.paper.controls")


def _enabled(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class PaperTradingDisabledError(RuntimeError):
    pass


class PaperTradingKillSwitchError(RuntimeError):
    pass


class PaperTradingStorageError(PaperTradingDisabledError):
    pass


class PaperTradingService:
    """Paper-only execution boundary.

    The service never calls a broker order endpoint. Opening new simulated
    positions requires explicit environment activation and an open kill switch.
    Monitoring/closing remains available even when new entries are disabled.
    """

    def __init__(
        self,
        runtime: PaperTradingRuntime | None = None,
        *,
        enabled: bool | None = None,
        environment_kill_switch: bool | None = None,
        notifications: Any | None = None,
    ) -> None:
        self.runtime = runtime or PaperTradingRuntime()
        self.notifications = notifications
        self.regime_gate: Any = None
        self.enabled = (
            _enabled("TRENDFORGE_PAPER_TRADING_ENABLED", False)
            if enabled is None
            else bool(enabled)
        )
        self.environment_kill_switch = (
            _enabled(
                "TRENDFORGE_PAPER_TRADING_KILL_SWITCH",
                True,
            )
            if environment_kill_switch is None
            else bool(environment_kill_switch)
        )
        self.runtime_kill_switch = False
        self._entry_lock = threading.RLock()
        self._kill_switch_storage: dict[str, Any] = {"status": "process_memory_only"}
        self._position_restore: dict[str, Any] = {"status": "not_run"}
        self.restored_open_trades = 0
        loader = getattr(self.runtime, "load_kill_switch", None)
        if callable(loader):
            try:
                restored = loader()
                if restored is not None:
                    self.runtime_kill_switch = bool(restored)
                    self._kill_switch_storage = {"status": "persisted"}
            except Exception:
                self._kill_persistence_failed()

    @property
    def kill_switch(self) -> bool:
        return bool(self.environment_kill_switch or self.runtime_kill_switch)

    @property
    def can_open_new_positions(self) -> bool:
        return bool(
            self.enabled
            and not self.kill_switch
            and self.entry_storage_policy()["entry_allowed"]
        )

    def entry_storage_policy(self) -> dict[str, Any]:
        repository = getattr(self.runtime, "trades", None)
        database = getattr(repository, "db", None)
        actual_path = getattr(database, "db_path", None)
        policy = paper_entry_storage_policy(runtime_database_path=actual_path)
        if cloud_read_only():
            return {
                **policy,
                "entry_allowed": False,
                "mode": "blocked",
                "reason": "cloud_read_only",
                "message": "This cloud service is read-only; paper entries run on the PC.",
            }
        if self._position_restore["status"] in {"restoring", "unavailable"}:
            return {
                **policy,
                "entry_allowed": False,
                "mode": "blocked",
                "reason": "position_restore_unavailable",
                "message": "Paper position restoration is unavailable; new entries are blocked.",
            }
        if (
            policy["mode"] == "durable"
            and self._kill_switch_storage["status"] != "persisted"
        ):
            return {
                **policy,
                "entry_allowed": False,
                "mode": "blocked",
                "reason": "kill_control_storage_unavailable",
                "message": "Saved paper kill-switch state is unavailable; new entries are blocked.",
            }
        return policy

    def _kill_persistence_failed(self) -> None:
        # Fail closed in memory even when the database cannot record the kill.
        self.runtime_kill_switch = True
        reference = uuid4().hex[:12]
        self._kill_switch_storage = {"status": "unavailable", "reference": reference}
        _LOG.warning("paper_kill_persistence_unavailable reference=%s", reference)

    def restore_open(self) -> int:
        with self._entry_lock:
            self._position_restore = {"status": "restoring"}
            try:
                restored = int(self.runtime.restore_open())
                if restored < 0:
                    raise ValueError("Invalid restored position count")
            except Exception:
                reference = uuid4().hex[:12]
                self._position_restore = {
                    "status": "unavailable",
                    "reference": reference,
                }
                _LOG.warning("paper_restore_unavailable reference=%s", reference)
                raise RuntimeError(
                    "Paper position restoration is unavailable"
                ) from None
            self.restored_open_trades = restored
            if isinstance(self.runtime, PaperTradingRuntime):
                self.restored_open_trades = len(self.runtime._trade_ids)
            self._position_restore = {
                "status": "restored",
                "open_trades": self.restored_open_trades,
            }
            return restored

    def open(
        self,
        order: Any,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        with self._entry_lock:
            return self._open(order, now=now)

    def _open(self, order: Any, *, now: datetime | None = None) -> dict[str, Any]:
        if cloud_read_only():
            raise PaperTradingDisabledError(
                "This cloud service is read-only; paper entries run on the PC."
            )
        if not self.enabled:
            message = "Paper trading is disabled by production configuration"
            self._notify_paper_blocked(order, message)
            raise PaperTradingDisabledError(message)
        if self.kill_switch:
            message = "Paper trading kill switch is active"
            self._notify_paper_blocked(order, message)
            raise PaperTradingKillSwitchError(message)

        policy = self.entry_storage_policy()
        if not policy["entry_allowed"]:
            message = policy["message"]
            self._notify_paper_blocked(order, message)
            raise PaperTradingStorageError(message)

        with getattr(self.runtime, "_state_lock", nullcontext()):
            from scanner.positional_paper import risk_enabled

            if risk_enabled():
                self._check_selected_risk_entry(order, now=now)
            if os.getenv("TRENDFORGE_PAPER_POLICY_VERSION") == "pc-paper-v1":
                self._check_pc_order(order, now=now)
            trade_id = self.runtime.open(order, now=now)
        self._notify_paper_opened(order, trade_id)
        return {
            "status": "opened",
            "trade_id": trade_id,
            **self.snapshot(),
        }

    def _check_selected_risk_entry(self, order, *, now):
        """Recheck cost-aware quantity and index evidence at the final entry boundary."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from scanner import positional_risk
        from services.approved_admission import evaluate
        from services.paper_auto_entry_service import PaperAutoEntryService

        plan = getattr(order, "paper_plan", None)
        if not positional_risk.active(plan):
            raise ValueError("A current risk-based positional plan is required")
        price, quantity, stop, target = self.runtime._order_values(order)
        checker = getattr(self, "_risk_entry_checker", None)
        if checker is None:
            checker = self._risk_entry_checker = PaperAutoEntryService(self)
        checker.regime_gate = getattr(self, "regime_gate", None)
        current = now or datetime.now(ZoneInfo("Asia/Kolkata"))
        current = (
            current.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
            if current.tzinfo is None
            else current.astimezone(ZoneInfo("Asia/Kolkata"))
        )
        candidate = {
            "symbol": order.symbol, "strategy_id": order.strategy_id,
            "technical_mode": order.trade_mode,
            "paper_plan": plan, "execution_eligible": True,
            "signal": {"entry": price, "stoploss": stop, "target2": target,
                       "overall_score": getattr(order, "strategy_score", 100),
                       "confidence": getattr(order, "consensus_score", 100)},
        }
        checked = evaluate(checker, candidate, now=current)
        if not checked["approved"] or quantity > checked["quantity"]:
            raise ValueError("Current index, risk or account policy rejects this paper entry")

    def _check_pc_order(self, order, *, now):
        """Apply the PC account limits to supervised and automated entries alike."""
        from services.paper_auto_entry_service import PaperAutoEntryService

        checker = getattr(self, "_pc_entry_checker", None)
        if checker is None:
            checker = self._pc_entry_checker = PaperAutoEntryService(self)
        limits = checker.account_entry_limits(now)
        if limits["reasons"]:
            raise ValueError("PC paper account entry limit reached or unavailable")
        price, quantity, stop, target = self.runtime._order_values(order)
        if stop <= 0 or (target <= 0 and not getattr(order, "paper_plan", None)):
            raise ValueError("PC paper entries require protective stop and target")
        if not getattr(order, "paper_plan", None):
            direction = -1 if str(order.side).upper() in {"SELL", "SHORT"} else 1
            risk = (price - stop) * direction
            reward = (target - price) * direction
            if risk <= 0 or reward / risk < checker.minimum_rr:
                raise ValueError("PC paper entry has invalid stop or reward/risk")
        allowed_quantity, _, _ = checker._quantity(price, stop)
        from services.basket_paper_plan import EXPANSION_VERSION, FIXED_ALLOCATION
        from services.basket_paper_plan import STRATEGY_IDS as basket_ids
        from services.basket_paper_plan import VERSION as basket_version

        plan = getattr(order, "paper_plan", None)
        from services import positional_paper_plan
        from scanner.positional_paper import NETVOL
        from scanner.positional_risk import active as risk_sized

        # _order_values above validates the full versioned plan and economics.
        if (
            isinstance(plan, dict)
            and getattr(order, "strategy_id", None) in basket_ids
            and not risk_sized(plan)
            and (plan.get("policy_version") in {basket_version, EXPANSION_VERSION}
                 or (positional_paper_plan.supported(plan) and plan["strategy_id"] == NETVOL))
        ):
            from services.approved_admission import economics

            fees = economics(plan, price)["entry_fee_per_share"]
            allowed_quantity = math.floor(
                min(
                    FIXED_ALLOCATION,
                    checker.capital
                    * min(50, checker.max_capital_per_trade_percent)
                    / 100,
                )
                / (price + fees)
            )
        if quantity > allowed_quantity:
            raise ValueError("PC paper entry exceeds per-trade risk or capital")
        committed = math.fsum(
            position.quantity * position.average_price
            for position in self.runtime.portfolio.positions.values()
        )
        realized = float(self.runtime.trades.realized_pnl())
        if not math.isfinite(realized) or not math.isfinite(committed):
            raise ValueError("PC paper account capital is unavailable")
        available = max(
            0.0,
            min(
                checker.max_deployed_capital,
                checker.capital + realized - checker.cash_reserve,
            )
            - committed,
        )
        if quantity * price > available + 1e-6:
            raise ValueError("PC paper entry exceeds remaining account capital")

    def monitor(
        self,
        quotes: dict[str, float],
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        normalized = {
            str(symbol).strip().upper(): float(price)
            for symbol, price in (quotes or {}).items()
            if str(symbol).strip()
        }
        closed = self.runtime.monitor(
            normalized,
            now=now,
        )
        for row in closed:
            self._notify_paper_closed(row)
        return {
            "status": "monitored",
            "closed": closed,
            **self.snapshot(),
        }

    def close_strategy_exit(
        self,
        symbol: str,
        exit_price: float,
        *,
        exit_signal: str,
        exit_signal_at: str | None = None,
        exit_strategy_score: float | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Close a simulated position on a strategy exit or an owner manual exit.

        Closing is always allowed even when new paper entries are disabled or
        the kill switch is active. This method never calls a broker endpoint.
        """
        row = self.runtime.close_strategy_exit(
            symbol,
            exit_price,
            exit_signal=exit_signal,
            exit_signal_at=exit_signal_at,
            exit_strategy_score=exit_strategy_score,
            now=now,
        )
        self._notify_paper_closed(row)
        return {
            "status": "closed",
            "closed": row,
            **self.snapshot(),
        }

    def set_runtime_kill_switch(
        self,
        enabled: bool,
    ) -> dict[str, Any]:
        with self._entry_lock:
            previous = self.runtime_kill_switch
            if enabled:
                self.runtime_kill_switch = True
            saver = getattr(self.runtime, "save_kill_switch", None)
            try:
                persisted = saver(bool(enabled)) if callable(saver) else False
            except Exception:
                self._kill_persistence_failed()
            else:
                self.runtime_kill_switch = bool(enabled)
                self._kill_switch_storage = {
                    "status": "persisted" if persisted else "process_memory_only"
                }
            changed = previous != self.runtime_kill_switch
        if changed:
            self._notify_kill_switch(self.runtime_kill_switch)
        return self.health()

    def update_staged_candle(self, symbol, candle, *, bar_at):
        return self.runtime.update_staged_candle(symbol, candle, bar_at=bar_at)

    def _notify_paper_blocked(
        self,
        order: Any,
        reason: str,
    ) -> None:
        method = getattr(
            self.notifications,
            "paper_open_blocked",
            None,
        )
        if not callable(method):
            return
        try:
            method(
                symbol=getattr(order, "symbol", None),
                reason=reason,
            )
        except Exception:
            pass

    def _notify_paper_opened(
        self,
        order: Any,
        trade_id: Any,
    ) -> None:
        method = getattr(
            self.notifications,
            "paper_opened",
            None,
        )
        if not callable(method):
            return
        try:
            method(
                trade_id=trade_id,
                symbol=getattr(order, "symbol", ""),
                side=getattr(order, "side", "BUY"),
                quantity=getattr(order, "quantity", 0),
                entry_price=getattr(order, "price", 0.0),
                stoploss=getattr(order, "stoploss", None),
                target=getattr(order, "target2", None),
                source="paper_trading",
            )
        except Exception:
            # Notification routing is observational and must never
            # change the paper-trading outcome.
            pass

    def _notify_paper_closed(
        self,
        row: dict[str, Any],
    ) -> None:
        method = getattr(
            self.notifications,
            "paper_closed",
            None,
        )
        if not callable(method):
            return
        try:
            method(
                row,
                source="paper_trading",
            )
        except Exception:
            pass

    def _notify_kill_switch(
        self,
        enabled: bool,
    ) -> None:
        method = getattr(
            self.notifications,
            "kill_switch_changed",
            None,
        )
        if not callable(method):
            return
        try:
            method(enabled=enabled)
        except Exception:
            pass

    def snapshot(self) -> dict[str, Any]:
        payload = dict(self.runtime.snapshot())
        policy = self.entry_storage_policy()
        payload.update(
            {
                "mode": "paper_only",
                "broker_orders_allowed": False,
                "enabled": self.enabled,
                "kill_switch": self.kill_switch,
                "environment_kill_switch": (self.environment_kill_switch),
                "runtime_kill_switch": (self.runtime_kill_switch),
                "can_open_new_positions": (
                    bool(
                        self.enabled
                        and not self.kill_switch
                        and policy["entry_allowed"]
                    )
                ),
                "entry_storage_policy": policy,
                "kill_switch_storage": dict(self._kill_switch_storage),
                "position_restore": dict(self._position_restore),
            }
        )
        return payload

    def health(self) -> dict[str, Any]:
        policy = self.entry_storage_policy()
        can_open = bool(
            self.enabled and not self.kill_switch and policy["entry_allowed"]
        )
        portfolio = getattr(self.runtime, "portfolio", None)
        positions = getattr(portfolio, "positions", {})
        open_positions = len(positions) if isinstance(positions, dict) else 0
        return {
            "status": (
                "ready" if can_open else "locked" if self.enabled else "disabled"
            ),
            "mode": "paper_only",
            "broker_orders_allowed": False,
            "enabled": self.enabled,
            "kill_switch": self.kill_switch,
            "environment_kill_switch": (self.environment_kill_switch),
            "runtime_kill_switch": self.runtime_kill_switch,
            "can_open_new_positions": (can_open),
            "entry_storage_policy": policy,
            "kill_switch_storage": dict(self._kill_switch_storage),
            "position_restore": dict(self._position_restore),
            "open_positions": open_positions,
            "restored_open_trades": (self.restored_open_trades),
            "market_open_time_ist": "09:15",
            "entry_cutoff_time_ist": "15:00",
            "force_exit_time_ist": "15:00",
            "intraday_force_exit_time_ist": "15:00",
            "swing_force_exit_time_ist": None,
        }

    def close(self) -> None:
        self.runtime.close()


__all__ = [
    "PaperTradingDisabledError",
    "PaperTradingKillSwitchError",
    "PaperTradingStorageError",
    "PaperTradingService",
]
