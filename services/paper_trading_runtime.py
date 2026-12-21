"""Persistent paper-trading runtime with SL, targets and strategy exits."""

from __future__ import annotations

import json
import threading
from datetime import datetime, time
from math import fsum, isfinite
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from database.repositories.trade_repository import TradeRepository
from execution.portfolio_manager import PortfolioManager
from scanner.ema_pivot_setups import EMA_PIVOT_SETUPS
from services.staged_paper_plan import validate_plan
from services.trading_calendar import is_market_day


class PaperTradingRuntime:
    FORCE_EXIT_TIME = time(15, 0)
    MARKET_OPEN_TIME = time(9, 15)
    MARKET_TZ = ZoneInfo("Asia/Kolkata")
    KILL_SWITCH_SETTING = "paper_trading.runtime_kill_switch"

    def __init__(self, portfolio=None, trades=None) -> None:
        self.portfolio = portfolio or PortfolioManager()
        self.trades = trades or TradeRepository()
        self._trade_ids: dict[str, int] = {}
        self._state_lock = threading.RLock()

    def load_kill_switch(self) -> bool | None:
        """Read the entry kill state from the same database as paper trades.

        Legacy injected repositories without a database do not support durable
        settings. Actual database failures propagate so the service can lock
        entries rather than silently reset an unreadable kill state.
        """
        database = getattr(self.trades, "db", None)
        if database is None:
            return None
        row = database.fetchone(
            "SELECT value FROM settings WHERE key = ?",
            (self.KILL_SWITCH_SETTING,),
        )
        if row is None:
            return False
        value = row["value"]
        if value not in {"true", "false"}:
            raise ValueError("Stored paper kill-switch state is invalid")
        return value == "true"

    def save_kill_switch(self, enabled: bool) -> bool:
        """Persist the kill state; success means the shared DB committed it."""
        database = getattr(self.trades, "db", None)
        if database is None:
            return False
        database.execute(
            """
            INSERT INTO settings(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (
                self.KILL_SWITCH_SETTING,
                "true" if enabled else "false",
                datetime.now(self.MARKET_TZ).isoformat(),
            ),
        )
        return True

    @classmethod
    def _market_time(cls, now: datetime) -> time:
        return now.astimezone(cls.MARKET_TZ).time() if now.tzinfo else now.time()

    @classmethod
    def _can_open(cls, now: datetime) -> bool:
        local = now.astimezone(cls.MARKET_TZ) if now.tzinfo else now
        return (
            is_market_day(local)
            and cls.MARKET_OPEN_TIME <= local.time() < cls.FORCE_EXIT_TIME
        )

    @staticmethod
    def _optional_text(order: Any, name: str, *, lower=False, upper=False):
        value = str(getattr(order, name, "") or "").strip()
        if not value:
            return None
        if lower:
            return value.lower()
        if upper:
            return value.upper()
        return value

    @staticmethod
    def _optional_float(order: Any, name: str):
        value = getattr(order, name, None)
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if isfinite(number) else None

    @staticmethod
    def _finite_level(value: Any, name: str, *, positive: bool = False) -> float:
        if isinstance(value, bool):
            raise ValueError(f"{name} must be a finite number")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{name} must be a finite number") from None
        if not isfinite(number) or (number <= 0 if positive else number < 0):
            qualifier = "positive" if positive else "non-negative"
            raise ValueError(f"{name} must be finite and {qualifier}")
        return number

    @classmethod
    def _order_values(cls, order: Any) -> tuple[float, int, float, float]:
        price = cls._finite_level(order.price, "entry_price", positive=True)
        quantity = cls._finite_level(order.quantity, "quantity", positive=True)
        if not quantity.is_integer():
            raise ValueError("quantity must be a positive integer")
        if not isfinite(price * quantity):
            raise ValueError("Paper position value must be finite")
        raw_stop = getattr(order, "stoploss", None)
        raw_target = getattr(order, "target2", None)
        stop = cls._finite_level(0.0 if raw_stop is None else raw_stop, "stoploss")
        target = cls._finite_level(0.0 if raw_target is None else raw_target, "target2")
        side = str(getattr(order, "side", "BUY")).strip().upper()
        mode = (
            str(getattr(order, "trade_mode", "intraday") or "intraday").strip().lower()
        )
        if side not in {"BUY", "SELL", "SHORT"}:
            raise ValueError("Paper side must be BUY or SHORT/SELL")
        staged = validate_plan(
            str(getattr(order, "strategy_id", "") or ""),
            getattr(order, "paper_plan", None),
            entry=price,
            stop=stop,
            target=target,
            mode=mode,
            restoring=getattr(order, "restoring", False),
        )
        from services.approved_paper_plan import is_approved

        if (
            staged
            and (
                not is_approved(staged)
                or staged["annual"]
                or staged.get("partial_exits")
            )
            and quantity < 2
            and (not getattr(order, "restoring", False) or not staged["partial_taken"])
        ):
            raise ValueError("Staged entries require at least two shares")
        if (
            side in {"SELL", "SHORT"}
            and staged is None
            and (mode != "intraday" or not 0 < target < price < stop)
        ):
            raise ValueError(
                "Short entries require intraday mode and target < entry < stop"
            )
        if staged and (side in {"SELL", "SHORT"}) != (
            (
                staged["direction"]
                if is_approved(staged)
                else EMA_PIVOT_SETUPS[order.strategy_id].direction
            )
            == -1
        ):
            raise ValueError("Staged paper side mismatch")
        return price, int(quantity), stop, target

    @classmethod
    def _validate_mark(cls, position: Any, price: float) -> float:
        entry = cls._finite_level(position.average_price, "entry_price", positive=True)
        quantity = cls._finite_level(position.quantity, "quantity", positive=True)
        notional = entry * quantity
        pnl = (price - entry) * quantity
        if (
            not isfinite(notional)
            or notional <= 0
            or not isfinite(price * quantity)
            or not isfinite(pnl)
        ):
            raise ValueError("Paper mark produces non-finite P&L")
        pnl_percent = (pnl / notional) * 100.0
        if not isfinite(pnl_percent):
            raise ValueError("Paper mark produces non-finite P&L")
        pnl = -pnl if position.side in {"SELL", "SHORT"} else pnl
        from services.approved_admission import economics

        source = economics(getattr(position, "paper_plan", None), entry)
        return pnl - quantity * source["entry_fee_per_share"] if source else pnl

    @staticmethod
    def _finite_total(values) -> float:
        try:
            total = fsum(float(value) for value in values)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Paper P&L totals must be finite") from None
        if not isfinite(total):
            raise ValueError("Paper P&L totals must be finite")
        return total

    def _pnl_totals(
        self,
        marked_pnls: dict[str, float] | None = None,
        closing: set[str] | None = None,
    ) -> tuple[float, float, float]:
        """Project complete reported balances before any mark or close is saved."""
        marked_pnls = marked_pnls or {}
        closing = closing or set()
        realized_fn = getattr(self.trades, "realized_pnl", None)
        try:
            saved_realized = float(realized_fn()) if callable(realized_fn) else 0.0
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Paper P&L totals must be finite") from None
        realized_values = [saved_realized]
        unrealized_values = []
        for symbol, position in self.portfolio.positions.items():
            pnl = marked_pnls.get(symbol, position.pnl)
            if symbol in closing:
                realized_values.append(pnl)
            else:
                unrealized_values.append(pnl)
        realized = self._finite_total(realized_values)
        unrealized = self._finite_total(unrealized_values)
        total = self._finite_total((realized, unrealized))
        return unrealized, realized, total

    def open(self, order: Any, now: datetime | None = None) -> int:
        with self._state_lock:
            return self._open(order, now=now)

    def _open(self, order: Any, now: datetime | None = None) -> int:
        now = now or datetime.now(self.MARKET_TZ)
        if not self._can_open(now):
            raise ValueError(
                "Paper trading entries are allowed only during NSE market "
                "hours (09:15-15:00 IST, weekdays)"
            )
        symbol = str(order.symbol).upper()
        if symbol in self.portfolio.positions:
            raise ValueError(f"Paper position already open for {symbol}")
        trade_mode = (
            str(getattr(order, "trade_mode", "intraday") or "intraday").strip().lower()
        )
        from services.approved_paper_plan import is_approved

        approved_plan = is_approved(getattr(order, "paper_plan", None))
        if trade_mode not in {"intraday", "swing"} and not (
            trade_mode == "positional"
            and (
                getattr(order, "strategy_id", None) in EMA_PIVOT_SETUPS or approved_plan
            )
        ):
            raise ValueError("trade_mode must be intraday or swing")

        price, quantity, stop, target = self._order_values(order)
        side = str(order.side).strip().upper()
        if side not in {"BUY", "SELL", "SHORT"}:
            raise ValueError("Paper side must be BUY or SHORT/SELL")
        if (
            side in {"SELL", "SHORT"}
            and getattr(order, "strategy_id", None) not in EMA_PIVOT_SETUPS
            and not approved_plan
            and (trade_mode != "intraday" or not 0 < target < price < stop)
        ):
            raise ValueError(
                "Short entries require intraday mode and target < entry < stop"
            )
        # A previously corrupted ledger must not gain a new position before
        # the response's accounting snapshot discovers the invalid balances.
        self._pnl_totals()
        values = dict(
            symbol=symbol,
            side=side,
            quantity=quantity,
            entry_price=price,
            stoploss=stop,
            target=target,
            status="OPEN",
            created_at=(
                now.astimezone(self.MARKET_TZ)
                if now.tzinfo
                else now.replace(tzinfo=self.MARKET_TZ)
            ).isoformat(),
            trade_mode=trade_mode,
            strategy_id=self._optional_text(order, "strategy_id", lower=True),
            strategy_name=self._optional_text(order, "strategy_name"),
            strategy_source=self._optional_text(order, "strategy_source"),
            source_scan_run_id=self._optional_text(order, "source_scan_run_id"),
            validation_run_id=self._optional_text(order, "validation_run_id"),
            strategy_score=self._optional_float(order, "strategy_score"),
            consensus_score=self._optional_float(order, "consensus_score"),
            entry_signal=self._optional_text(order, "entry_signal", upper=True),
            entry_bar_at=self._optional_text(order, "entry_bar_at"),
            admission_mode=self._optional_text(order, "admission_mode"),
            research_policy_id=self._optional_text(order, "research_policy_id"),
        )
        if getattr(order, "paper_plan", None) is not None:
            values["paper_plan"] = {**order.paper_plan, "original_quantity": quantity}
            from services.strategy_provenance import new_plan_identity

            values["paper_plan"]["strategy_provenance"] = new_plan_identity(
                values["strategy_id"], values["paper_plan"]
            )
        # Use the validated values for both persistence and in-memory marks.
        # Stage portfolio admission before saving. The state lock prevents
        # monitoring/snapshots from seeing an order that is not yet committed.
        try:
            self.portfolio.add(SimpleNamespace(**values, price=price, target2=target))
            from services.approved_admission import economics

            source = economics(values.get("paper_plan"), price)
            if source:
                position = self.portfolio.positions[symbol]
                position.ltp = source["entry_raw_price"]
                position.pnl = self._validate_mark(position, source["entry_raw_price"])
                position.pnl_percent = 100 * position.pnl / (price * quantity)
            trade_id = self.trades.save(**values)
        except Exception:
            self.portfolio.positions.pop(symbol, None)
            raise
        self._trade_ids[symbol] = trade_id
        return trade_id

    def restore_open(self) -> int:
        with self._state_lock:
            return self._restore_open()

    def _restore_open(self) -> int:
        restored = 0
        staged = PortfolioManager()
        staged_ids = {}
        seen = set()
        for raw in self.trades.open_trades():
            row = dict(raw) if not isinstance(raw, dict) else raw
            if not isinstance(row.get("symbol"), str):
                raise ValueError("Invalid saved paper symbol")
            symbol = row["symbol"].strip().upper()
            if not symbol or symbol in seen:
                raise ValueError("Duplicate or invalid saved paper symbol")
            seen.add(symbol)
            if symbol in self.portfolio.positions:
                if self._trade_ids.get(symbol) != int(row["id"]):
                    raise ValueError(
                        "Saved paper position identity disagrees with memory"
                    )
                continue
            trade_mode = (
                str(row.get("trade_mode", "intraday") or "intraday").strip().lower()
            )
            order = SimpleNamespace(
                symbol=symbol,
                side=row["side"],
                quantity=row["quantity"],
                price=float(row["entry_price"]),
                stoploss=float(row["stoploss"] or 0.0),
                target2=float(row["target"] or 0.0),
                trade_mode=trade_mode,
                strategy_id=row.get("strategy_id"),
                strategy_name=row.get("strategy_name"),
                strategy_source=row.get("strategy_source"),
                source_scan_run_id=row.get("source_scan_run_id"),
                validation_run_id=row.get("validation_run_id"),
                strategy_score=float(row.get("strategy_score") or 0.0),
                consensus_score=float(row.get("consensus_score") or 0.0),
                entry_signal=row.get("entry_signal"),
                entry_bar_at=row.get("entry_bar_at"),
                admission_mode=row.get("admission_mode"),
                research_policy_id=row.get("research_policy_id"),
                created_at=row.get("created_at"),
                paper_plan=json.loads(row["paper_plan_json"])
                if row.get("paper_plan_json")
                else None,
                restoring=True,
            )
            _, quantity, _, _ = self._order_values(order)
            order.quantity = quantity
            order.strategy_score = self._optional_float(order, "strategy_score") or 0.0
            order.consensus_score = (
                self._optional_float(order, "consensus_score") or 0.0
            )
            staged.add(order)
            from services.approved_admission import economics

            source = economics(order.paper_plan, order.price)
            if source:
                position = staged.positions[symbol]
                position.ltp = source["entry_raw_price"]
                position.pnl = self._validate_mark(position, position.ltp)
                position.pnl_percent = (
                    100 * position.pnl / (position.average_price * position.quantity)
                )
            staged_ids[symbol] = int(row["id"])
            restored += 1
        # No partial in-memory restoration if any later ledger row is invalid.
        self.portfolio.positions.update(staged.positions)
        self._trade_ids.update(staged_ids)
        return restored

    @classmethod
    def _exit_reason(
        cls,
        position,
        ltp: float,
        now: datetime,
    ) -> str | None:
        side = str(position.side).upper()
        trade_mode = (
            str(getattr(position, "trade_mode", "intraday") or "intraday")
            .strip()
            .lower()
        )
        if trade_mode == "intraday" and cls._market_time(now) >= cls.FORCE_EXIT_TIME:
            return "FORCE_EXIT_15_00_IST"
        entered = getattr(position, "entry_at", None)
        if trade_mode == "intraday" and entered:
            entry_stamp = datetime.fromisoformat(entered)
            local = now.astimezone(cls.MARKET_TZ) if now.tzinfo else now
            entry_local = (
                entry_stamp.astimezone(cls.MARKET_TZ)
                if entry_stamp.tzinfo
                else entry_stamp
            )
            if entry_local.date() < local.date():
                return "MISSED_INTRADAY_SQUARE_OFF"
        from services.approved_paper_plan import is_approved

        plan = getattr(position, "paper_plan", None)
        from services.positional_paper_plan import targets_allowed

        if is_approved(plan) and not plan.get("stop_is_resting_order"):
            if targets_allowed(plan) and position.target2 and (
                (side in {"SELL", "SHORT"} and ltp <= position.target2)
                or (side not in {"SELL", "SHORT"} and ltp >= position.target2)
            ):
                return "TARGET"
            return None
        if side in {"SELL", "SHORT"}:
            if position.stoploss and ltp >= position.stoploss:
                return "STOPLOSS"
            if position.target2 and ltp <= position.target2:
                return "TARGET"
        else:
            if position.stoploss and ltp <= position.stoploss:
                return "STOPLOSS"
            if position.target2 and ltp >= position.target2:
                return "TARGET"
        return None

    def _persist_close(
        self,
        trade_id: int | None,
        exit_price: float,
        *,
        exit_reason: str,
        exit_signal: str | None = None,
        exit_signal_at: str | None = None,
        exit_strategy_score: float | None = None,
        now: datetime | None = None,
    ) -> None:
        if trade_id is None:
            return
        method = getattr(self.trades, "close_trade", None)
        if not callable(method):
            return
        try:
            method(
                trade_id,
                exit_price,
                exit_reason=exit_reason,
                exit_signal=exit_signal,
                exit_signal_at=exit_signal_at,
                exit_strategy_score=exit_strategy_score,
                closed_at=(
                    (
                        now.replace(tzinfo=self.MARKET_TZ)
                        if now and now.tzinfo is None
                        else now
                    )
                    or datetime.now(self.MARKET_TZ)
                )
                .astimezone(self.MARKET_TZ)
                .isoformat(),
            )
        except TypeError:
            # Backward-compatible for repository doubles used by older tests.
            method(trade_id, exit_price)
        getter = getattr(self.trades, "get", None)
        saved = getter(trade_id) if callable(getter) else None
        return (
            dict(saved)
            if saved is not None and dict(saved).get("cost_model_version")
            else None
        )

    @staticmethod
    def _closed_row(
        *,
        trade_id: int | None,
        symbol: str,
        position: Any,
        exit_price: float,
        reason: str,
        exit_signal: str | None = None,
        exit_signal_at: str | None = None,
        exit_strategy_score: float | None = None,
    ) -> dict[str, Any]:
        return {
            "trade_id": trade_id,
            "symbol": symbol,
            "exit_price": exit_price,
            "pnl": position.pnl,
            "reason": reason,
            "strategy_id": getattr(position, "strategy_id", None),
            "strategy_name": getattr(position, "strategy_name", None),
            "strategy_source": getattr(position, "strategy_source", None),
            "source_scan_run_id": getattr(position, "source_scan_run_id", None),
            "validation_run_id": getattr(position, "validation_run_id", None),
            "admission_mode": getattr(position, "admission_mode", None),
            "research_policy_id": getattr(position, "research_policy_id", None),
            "trade_mode": getattr(position, "trade_mode", None),
            "exit_signal": exit_signal,
            "exit_signal_at": exit_signal_at,
            "exit_strategy_score": exit_strategy_score,
        }

    def monitor(
        self,
        quotes: dict[str, float],
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        with self._state_lock:
            return self._monitor(quotes, now=now)

    def _monitor(
        self,
        quotes: dict[str, float],
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(self.MARKET_TZ)
        # Validate the complete supplied mark set before any position or trade
        # can be changed. One malformed quote must not leave a partial close.
        marks: dict[str, float] = {}
        marked_pnls: dict[str, float] = {}
        reasons: dict[str, str | None] = {}
        for symbol, position in list(self.portfolio.positions.items()):
            if symbol not in quotes:
                continue
            price = self._finite_level(quotes[symbol], "quote price", positive=True)
            marked_pnls[symbol] = self._validate_mark(position, price)
            marks[symbol] = price
            reasons[symbol] = self._exit_reason(position, price, now)
        self._pnl_totals(
            marked_pnls,
            {symbol for symbol, reason in reasons.items() if reason is not None},
        )
        from services.positional_paper_plan import targets_allowed

        closed = []
        for symbol, position in list(self.portfolio.positions.items()):
            if symbol not in marks:
                continue
            ltp = marks[symbol]
            self.portfolio.update(symbol, ltp)
            position.pnl = self._validate_mark(position, ltp)
            position.pnl_percent = (
                100 * position.pnl / (position.average_price * position.quantity)
            )
            reason = reasons[symbol]
            plan = getattr(position, "paper_plan", None)
            if (
                plan
                and targets_allowed(plan)
                and plan.get("partial_target")
                and not plan["partial_taken"]
                and reason
                not in {
                    "STOPLOSS",
                    "FORCE_EXIT_15_00_IST",
                    "MISSED_INTRADAY_SQUARE_OFF",
                }
            ):
                direction = -1 if position.side in {"SELL", "SHORT"} else 1
                if direction * (ltp - plan["partial_target"]) >= 0:
                    next_plan = {**plan, "partial_taken": True}
                    next_stop = (
                        position.stoploss
                        if plan["trailing"] or plan.get("policy_version")
                        else position.average_price
                    )
                    if plan.get("move_stop_to_breakeven"):
                        next_stop = max(position.stoploss, position.average_price)
                    if plan.get("post_partial_stop") is not None:
                        next_stop = max(next_stop, plan["post_partial_stop"])
                    next_plan["stoploss"] = next_stop
                    leg = self.trades.partial_close(
                        self._trade_ids[symbol],
                        ltp,
                        position.quantity // 2,
                        plan=next_plan,
                        stoploss=next_stop,
                        closed_at=(
                            now.replace(tzinfo=self.MARKET_TZ)
                            if now.tzinfo is None
                            else now
                        )
                        .astimezone(self.MARKET_TZ)
                        .isoformat(),
                    )
                    if leg is not None:
                        position.quantity -= leg["quantity"]
                        position.stoploss, position.paper_plan = next_stop, next_plan
                        self.portfolio.update(symbol, ltp)
                        position.pnl = self._validate_mark(position, ltp)
                        position.pnl_percent = (
                            100
                            * position.pnl
                            / (position.average_price * position.quantity)
                        )
                        closed.append({**leg, "partial": True})
            if reason is None:
                continue
            trade_id = self._trade_ids.get(symbol)
            economic = self._persist_close(
                trade_id,
                ltp,
                exit_reason=reason,
                now=now,
            )
            if economic:
                position.pnl = economic["pnl"]
            closed.append(
                self._closed_row(
                    trade_id=trade_id,
                    symbol=symbol,
                    position=position,
                    exit_price=economic["exit_price"] if economic else ltp,
                    reason=reason,
                )
            )
            self.portfolio.positions.pop(symbol, None)
            self._trade_ids.pop(symbol, None)
        return closed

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
        with self._state_lock:
            return self._close_strategy_exit(
                symbol,
                exit_price,
                exit_signal=exit_signal,
                exit_signal_at=exit_signal_at,
                exit_strategy_score=exit_strategy_score,
                now=now,
            )

    def _close_strategy_exit(
        self,
        symbol: str,
        exit_price: float,
        *,
        exit_signal: str,
        exit_signal_at: str | None = None,
        exit_strategy_score: float | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        resolved = str(symbol or "").strip().upper()
        if not resolved:
            raise ValueError("symbol is required")
        position = self.portfolio.positions.get(resolved)
        if position is None:
            raise ValueError(f"No open paper position for {resolved}")
        manual = str(exit_signal).strip().upper() == "MANUAL_PAPER_EXIT"
        if not getattr(position, "strategy_id", None) and not manual:
            raise ValueError(f"Paper position {resolved} has no strategy lineage")
        price = self._finite_level(exit_price, "exit_price", positive=True)
        projected_pnl = self._validate_mark(position, price)
        if exit_strategy_score is not None and not isfinite(float(exit_strategy_score)):
            raise ValueError("exit_strategy_score must be finite")
        self._pnl_totals({resolved: projected_pnl}, {resolved})

        current = now or datetime.now(self.MARKET_TZ)
        self.portfolio.update(resolved, price)
        trade_id = self._trade_ids.get(resolved)
        signal_name = str(exit_signal or "EXIT").strip().upper()
        signal_at = (
            str(exit_signal_at or "").strip()
            or current.astimezone(self.MARKET_TZ).isoformat()
        )
        economic = self._persist_close(
            trade_id,
            price,
            exit_reason="MANUAL_PAPER_EXIT" if manual else "STRATEGY_EXIT",
            exit_signal=signal_name,
            exit_signal_at=signal_at,
            exit_strategy_score=exit_strategy_score,
            now=current,
        )
        if economic:
            position.pnl = economic["pnl"]
        row = self._closed_row(
            trade_id=trade_id,
            symbol=resolved,
            position=position,
            exit_price=economic["exit_price"] if economic else price,
            reason="MANUAL_PAPER_EXIT" if manual else "STRATEGY_EXIT",
            exit_signal=signal_name,
            exit_signal_at=signal_at,
            exit_strategy_score=exit_strategy_score,
        )
        self.portfolio.positions.pop(resolved, None)
        self._trade_ids.pop(resolved, None)
        return row

    def update_staged_candle(self, symbol, candle, *, bar_at):
        """Tighten from newly completed closes exactly once, including recovery."""
        with self._state_lock:
            position = self.portfolio.positions.get(symbol)
            if position is None or not position.paper_plan:
                return False
            plan = dict(position.paper_plan)
            stamp = datetime.fromisoformat(bar_at)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=self.MARKET_TZ)
            entry = datetime.fromisoformat(position.entry_at)
            if stamp.date() < entry.astimezone(self.MARKET_TZ).date():
                return False
            if position.trade_mode == "intraday" and stamp < entry:
                # A bar may start before the fill but close after it.
                from datetime import timedelta

                if stamp + timedelta(minutes=15) <= entry:
                    return False
            if plan.get("last_candle_at") and stamp <= datetime.fromisoformat(
                plan["last_candle_at"]
            ):
                return False
            close = self._finite_level(
                candle["close"], "completed close", positive=True
            )
            atr = self._finite_level(
                candle["ATR_WILDER_14"], "completed ATR", positive=True
            )
            direction = -1 if position.side in {"SELL", "SHORT"} else 1
            best = plan.get("best_close")
            best = (
                close if best is None else (max if direction == 1 else min)(best, close)
            )
            stop = position.stoploss
            if plan["trailing"]:
                stop = (max if direction == 1 else min)(
                    stop, best - direction * 3 * atr
                )
            plan.update(best_close=best, last_candle_at=stamp.isoformat())
            self.trades.update_paper_plan(self._trade_ids[symbol], plan, stop)
            position.stoploss, position.paper_plan = stop, plan
            return True

    def close(self) -> None:
        with self._state_lock:
            closer = getattr(self.trades, "close", None)
            if callable(closer):
                closer()

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            return self._snapshot()

    def _snapshot(self) -> dict[str, Any]:
        unrealized, realized, total = self._pnl_totals()
        return {
            "open_positions": len(self.portfolio.positions),
            "positions": [
                {**dict(vars(p)), "signal": "HOLD"}
                if hasattr(p, "__dict__")
                else {
                    **{n: getattr(p, n) for n in getattr(p, "__slots__", [])},
                    "signal": "HOLD",
                }
                for p in self.portfolio.positions.values()
            ],
            "unrealized_pnl": unrealized,
            "realized_pnl": realized,
            "total_pnl": total,
        }


__all__ = ["PaperTradingRuntime"]
