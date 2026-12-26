"""Technical-only scanner, paper-trading handoff and backtest service.

R71.2 keeps fundamentals/enrichment outside this path. Historical OHLCV is
expected from a Kite-only market-data adapter. Technical signals use the
canonical IndicatorEngine and the same profile definitions for paper scans and
historical backtests.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd

from backtest.technical_realistic_engine import (
    TechnicalRealisticBacktestEngine,
    TechnicalRealisticConfig,
)
from config.scanner_capacity import MAX_SCAN_SYMBOLS, SCAN_BATCH_SIZE
from database.repositories.backtest_results import BacktestResultsRepository
from indicators.indicator_engine import IndicatorEngine
from scanner.ema_pivot_setups import EMA_PIVOT_SETUPS
from scanner.portfolio_policy import number
from scanner.strategy_registry import registry_readiness
from scanner.technical_strategy import (
    entry_decision,
    exit_decision,
    latest_signal,
    strategy_profile,
)
from scanner.workspace_strategies import validate_workspace_strategy, workspace_signal
from services.candle_batches import scan_candles
from services.stock_report_evidence import capture as capture_report_evidence

logger = logging.getLogger(__name__)


class TechnicalTradingValidationError(ValueError):
    """A fixed, local technical-request or candle validation message."""


_PUBLIC_PROVIDER_NAMES = frozenset(
    {
        "KiteProvider",
        "NSEProvider",
        "YFinanceProvider",
        "YahooProvider",
        "MarketDataAdapter",
        "RoutedMarketDataProvider",
    }
)


class TechnicalTradingService:
    VERSION = "R71.5-v1"
    MARKET_TZ = ZoneInfo("Asia/Kolkata")

    def __init__(
        self,
        *,
        market_data: Any,
        paper_auto_entry: Any | None = None,
        repository: BacktestResultsRepository | None = None,
        indicator_engine: IndicatorEngine | None = None,
    ) -> None:
        if market_data is None:
            raise TechnicalTradingValidationError("market_data is required")
        self.market_data = market_data
        self.paper_auto_entry = paper_auto_entry
        self._owns_repository = repository is None
        self.repository = repository or BacktestResultsRepository()
        self.indicators = indicator_engine or IndicatorEngine()
        from services.yearly_reference import YearlyReferenceCache

        self.yearly_references = YearlyReferenceCache()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _date_label(value: Any) -> str:
        try:
            return pd.Timestamp(value).isoformat()
        except Exception:
            return str(value)

    @staticmethod
    def _number(
        name: str,
        value: float,
        *,
        minimum: float,
        maximum: float,
    ) -> float:
        message = f"{name} must be between {minimum} and {maximum}"
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise TechnicalTradingValidationError(message) from None
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise TechnicalTradingValidationError(message)
        return number

    @staticmethod
    def _symbol(value: Any) -> str:
        symbol = str(value or "").strip().upper()
        if not symbol:
            raise TechnicalTradingValidationError("symbol is required")
        if len(symbol) > 30:
            raise TechnicalTradingValidationError(
                "symbol must be 30 characters or fewer"
            )
        return symbol

    @classmethod
    def _symbols(cls, values: list[str]) -> list[str]:
        ordered: list[str] = []
        seen: set[str] = set()
        for value in values or []:
            symbol = cls._symbol(value)
            if symbol not in seen:
                ordered.append(symbol)
                seen.add(symbol)
        if not ordered:
            raise TechnicalTradingValidationError("at least one symbol is required")
        if len(ordered) > MAX_SCAN_SYMBOLS:
            raise TechnicalTradingValidationError(
                f"technical scan supports at most {MAX_SCAN_SYMBOLS} symbols"
            )
        return ordered

    @staticmethod
    def _period(mode: str, period: str | None) -> tuple[Any, str]:
        try:
            profile = strategy_profile(mode)
        except ValueError:
            raise TechnicalTradingValidationError(
                "mode must be intraday, swing or positional"
            ) from None
        resolved = str(period or profile.default_period).strip().lower()
        if resolved not in profile.allowed_periods:
            raise TechnicalTradingValidationError(
                f"{profile.mode} period must be one of: "
                + ", ".join(profile.allowed_periods)
            )
        return profile, resolved

    @classmethod
    def _as_ist(cls, value: Any) -> pd.Timestamp | None:
        try:
            stamp = pd.Timestamp(value)
        except Exception:
            return None
        if pd.isna(stamp):
            return None
        if stamp.tzinfo is None:
            try:
                stamp = stamp.tz_localize(cls.MARKET_TZ)
            except Exception:
                return None
        else:
            try:
                stamp = stamp.tz_convert(cls.MARKET_TZ)
            except Exception:
                return None
        return stamp

    @classmethod
    def _completed_bars(
        cls,
        frame: pd.DataFrame,
        *,
        interval: str,
        now: datetime | None = None,
    ) -> pd.DataFrame:
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise TechnicalTradingValidationError("No historical market data returned")
        result = frame.sort_index().copy()
        current = now or datetime.now(cls.MARKET_TZ)
        if current.tzinfo is None:
            current = current.replace(tzinfo=cls.MARKET_TZ)
        else:
            current = current.astimezone(cls.MARKET_TZ)

        if pd.api.types.is_numeric_dtype(result.index.dtype):
            raise TechnicalTradingValidationError(
                "Historical candles require valid timestamps"
            )
        if result.index.has_duplicates:
            raise TechnicalTradingValidationError(
                "Historical candles contain duplicate timestamps"
            )
        stamps = [cls._as_ist(value) for value in result.index]
        if any(stamp is None for stamp in stamps):
            raise TechnicalTradingValidationError(
                "Historical candles require valid timestamps"
            )
        minutes = {
            "5m": 5,
            "10m": 10,
            "15m": 15,
            "30m": 30,
            "60m": 60,
            "1h": 60,
        }.get(interval)
        if interval == "1d":
            complete = [
                stamp is not None
                and (
                    stamp.date() < current.date()
                    or (
                        stamp.date() == current.date()
                        and current.time() >= time(15, 30)
                    )
                )
                for stamp in stamps
            ]
            result = result.loc[complete]
        elif minutes is not None:
            result = result.loc[
                [
                    stamp is not None and stamp + timedelta(minutes=minutes) <= current
                    for stamp in stamps
                ]
            ]

        if result.empty:
            raise TechnicalTradingValidationError("No completed candles available")
        return result

    @classmethod
    def _execution_block_reason(
        cls, frame: pd.DataFrame, *, mode: str, now: datetime
    ) -> str | None:
        from services.trading_calendar import is_market_day, latest_completed_session

        current = (
            now.replace(tzinfo=cls.MARKET_TZ)
            if now.tzinfo is None
            else now.astimezone(cls.MARKET_TZ)
        )
        stamp = cls._as_ist(frame.index[-1])
        if stamp is None:
            return "invalid_candle_timestamp"
        if mode == "intraday":
            if not is_market_day(current) or not time(9, 15) <= current.time() < time(
                14, 45
            ):
                return "intraday_entry_window_closed"
            if stamp.time() < time(9, 15):
                return "invalid_session_candle"
            close_at = stamp + timedelta(minutes=15)
            if (
                stamp.date() != current.date()
                or not 0 <= (current - close_at).total_seconds() < 900
            ):
                return "stale_candles"
            return None
        expected = latest_completed_session(current)
        return None if stamp.date() == expected else "stale_candles"

    @staticmethod
    def _scan_error(
        *,
        symbol: str,
        mode: str,
        interval: str,
        unavailable: bool = False,
        error: Exception | None = None,
        provider_failure=None,
    ) -> dict[str, Any]:
        reference = uuid4().hex[:12]
        validation = isinstance(error, TechnicalTradingValidationError)
        code = (
            "TECHNICAL_VALIDATION_FAILED"
            if validation
            else "MARKET_DATA_UNAVAILABLE"
            if unavailable
            else "TECHNICAL_ANALYSIS_FAILED"
        )
        logger.warning(
            "technical_scan_symbol_failed code=%s error_type=%s reference=%s",
            code,
            type(error).__name__ if error is not None else "ProviderFailure",
            reference,
        )
        message = (
            str(error)
            if validation
            else (
                "Kite candle data is unavailable"
                if unavailable
                else "Technical analysis failed"
            )
        )
        from services.scanner_data_health import detail, provider_detail

        data = (
            provider_detail(provider_failure)
            if unavailable
            else detail(
                "DAILY_WARMUP_NOT_READY"
                if validation and "completed candles" in str(error)
                else "ANNUAL_REFERENCE_MISSING"
                if validation and "prior-year" in str(error)
                else "CANDLE_HISTORY_INVALID"
            )
        )
        return {
            "symbol": symbol,
            "mode": mode,
            "interval": interval,
            "signal": "ERROR",
            "score": 0.0,
            "confidence": 0.0,
            "execution_eligible": False,
            "error": message if validation else f"{message} (reference: {reference})",
            "error_code": code,
            "error_reference": reference,
            "fundamentals_used": False,
            **data,
        }

    @classmethod
    def _intraday_entry_window_open(cls, row: pd.Series) -> bool:
        stamp = cls._as_ist(row.name)
        if stamp is None:
            return True
        return stamp.time() < time(14, 45)

    @classmethod
    def _intraday_session_exit(cls, row: pd.Series) -> bool:
        stamp = cls._as_ist(row.name)
        if stamp is None:
            return False
        return stamp.time() >= time(14, 45)

    def _provider_observation(self, symbols: list[str]) -> dict[str, Any]:
        method = getattr(self.market_data, "observability_snapshot", None)
        if not callable(method):
            return {}
        try:
            payload = method(symbols)
        except Exception:
            return {}
        if not isinstance(payload, dict):
            return {}
        # Provider diagnostics can contain exception text, URLs and credentials.
        # Keep useful attribution counts without forwarding those diagnostics.
        safe: dict[str, Any] = {}
        for name in (
            "fallback_count",
            "nse_resolution_count",
            "circuit_skip_count",
            "nse_resolver_attempts",
            "nse_resolver_skips",
        ):
            value = payload.get(name)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                safe[name] = value
        counts = payload.get("provider_counts")
        if isinstance(counts, dict):
            safe["provider_counts"] = {
                name: count
                for name, count in counts.items()
                if isinstance(name, str)
                and name in _PUBLIC_PROVIDER_NAMES
                and isinstance(count, int)
                and not isinstance(count, bool)
                and count >= 0
            }
        errors = payload.get("provider_errors_by_symbol")
        if isinstance(errors, dict):
            safe["provider_error_count"] = sum(
                len(values) for values in errors.values() if isinstance(values, list)
            )
        return safe

    @classmethod
    def _market_health(cls, payload: Any) -> dict[str, Any]:
        """Project readiness without upstream exception strings or transport data."""
        if not isinstance(payload, dict):
            return {"status": "unknown"}
        status = payload.get("status")
        safe: dict[str, Any] = {
            "status": status
            if isinstance(status, str)
            and status
            in {
                "healthy",
                "ok",
                "configured",
                "degraded",
                "unavailable",
                "unknown",
            }
            else "unknown",
        }
        for name in ("provider",):
            value = payload.get(name)
            if isinstance(value, str) and value in _PUBLIC_PROVIDER_NAMES:
                safe[name] = value
        for name in ("runtime_status", "auth_status"):
            value = payload.get(name)
            if isinstance(value, str) and value in {
                "runtime_verified",
                "not_probed",
                "failed",
                "configured",
                "not_configured",
                "api_key_missing",
                "access_token_missing",
            }:
                safe[name] = value
        for name in ("authenticated", "fallback_on_error"):
            if isinstance(payload.get(name), bool):
                safe[name] = payload[name]
        value = payload.get("max_workers")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            safe["max_workers"] = value
        providers = payload.get("providers")
        if isinstance(providers, list):
            safe["providers"] = [
                name
                for name in providers
                if isinstance(name, str) and name in _PUBLIC_PROVIDER_NAMES
            ]
        nested = payload.get("provider_health")
        if isinstance(nested, dict):
            safe["provider_health"] = (
                cls._market_health(nested)
                if "status" in nested
                else {
                    name: cls._market_health(health)
                    for name, health in nested.items()
                    if isinstance(name, str) and name in _PUBLIC_PROVIDER_NAMES
                }
            )
        return safe

    def readiness(self) -> dict[str, Any]:
        health = self._market_health(
            self.market_data.health()
            if callable(getattr(self.market_data, "health", None))
            else {"status": "unknown"}
        )
        paper = (
            self.paper_auto_entry.health()
            if self.paper_auto_entry is not None
            and callable(getattr(self.paper_auto_entry, "health", None))
            else {"status": "unavailable"}
        )
        return {
            "status": "ready",
            "version": self.VERSION,
            "data_policy": "kite_only",
            "fundamentals_used": False,
            "enrichment_used": False,
            "broker_orders_allowed": False,
            "paper_only_execution": True,
            "max_scan_symbols": MAX_SCAN_SYMBOLS,
            "scan_batch_size": SCAN_BATCH_SIZE,
            "backtest_engine": {
                "name": "TechnicalRealisticBacktestEngine",
                "version": TechnicalRealisticBacktestEngine.ENGINE_VERSION,
                "execution_model": (TechnicalRealisticBacktestEngine.EXECUTION_MODEL),
                "same_bar_priority": "stop",
                "intraday_forced_exit_ist": "15:00",
                "atr_bracket_execution": True,
            },
            "profiles": {
                mode: {
                    "interval": strategy_profile(mode).interval,
                    "default_period": strategy_profile(mode).default_period,
                    "allowed_periods": list(strategy_profile(mode).allowed_periods),
                    "entry_score": strategy_profile(mode).entry_score,
                    "stop_atr": strategy_profile(mode).stop_atr,
                    "reward_risk": strategy_profile(mode).reward_risk,
                }
                for mode in ("intraday", "swing", "positional")
            },
            "market_data": health,
            "paper_auto_entry": paper,
            "indicator_engine": (
                self.indicators.health()
                if callable(getattr(self.indicators, "health", None))
                else {"status": "unknown"}
            ),
            "strategy_registry": registry_readiness(),
            "strategy_execution_wiring": {
                "legacy_profile_service": "historical_compatibility_only",
                "active_catalog": "source-six-v1",
                "multi_strategy_scanner": "R72.5.2_available",
            },
        }

    def scan(
        self,
        *,
        symbols: list[str],
        mode: str,
        strategy_id: str | None = None,
        period: str | None = None,
        top_n: int = 20,
        execute_paper: bool = False,
        run_id: str | None = None,
        now: datetime | None = None,
        liquidity_confirmation: bool = False,
        tick_size: float = 0.05,
        progress=None,
        horizon=None,
        notify_paper: bool = True,
        include_report_evidence: bool = False,
    ) -> dict[str, Any]:
        if execute_paper and not notify_paper:
            raise TechnicalTradingValidationError(
                "Paper execution cannot be requested from a read-only report"
            )
        from scanner import expansion_setups as expansion
        from scanner import netvol_ema_rsi_pivot as netvol
        from scanner import positional_core
        from scanner.annual_exit_policy import AFFECTED
        from scanner.approved_strategies import active
        from scanner.vwma_yearly import STRATEGY_ID as VWMA_YEARLY_ID
        from scanner.weekly_floor import STRATEGY_ID as WEEKLY_FLOOR_ID

        is_netvol = strategy_id in netvol.STRATEGY_IDS
        core_netvol = positional_core.weekly_yearly(strategy_id)
        if core_netvol and mode != "positional":
            raise TechnicalTradingValidationError(
                "Daily Net Volume is retired; select weekly yearly signals"
            )
        is_expansion = strategy_id in expansion.SETUPS
        approved = active(strategy_id)
        shared_annual = strategy_id in AFFECTED
        vwma_yearly = strategy_id == VWMA_YEARLY_ID

        if strategy_id == WEEKLY_FLOOR_ID:
            from services.weekly_floor_research import WeeklyFloorResearch

            try:
                return WeeklyFloorResearch(self).scan(
                    symbols=symbols,
                    mode=mode,
                    period=period,
                    top_n=top_n,
                    execute_paper=execute_paper,
                    run_id=run_id,
                    now=now,
                    progress=progress,
                    tick_size=tick_size,
                    include_report_evidence=include_report_evidence,
                )
            except ValueError as exc:
                raise TechnicalTradingValidationError(str(exc)) from None
        profile, resolved_period = self._period(mode, period)
        weekly_netvol = is_netvol and profile.mode == "positional"
        if weekly_netvol:
            from dataclasses import replace

            profile = replace(profile, interval="1wk")
        try:
            registered_strategy = validate_workspace_strategy(mode, strategy_id)
        except ValueError:
            raise TechnicalTradingValidationError(
                "Choose a supported scanner strategy for this timeframe"
            ) from None

        if strategy_id is not None and execute_paper:
            raise TechnicalTradingValidationError(
                "Named workspace scanners are research-only"
            )
        requested = self._symbols(symbols)
        top_n = int(self._number("top_n", top_n, minimum=1, maximum=MAX_SCAN_SYMBOLS))
        run_id = str(run_id or "").strip() or f"tech-{uuid4().hex}"

        begin = getattr(self.market_data, "begin_observation", None)
        if callable(begin):
            begin()

        observed_now = now or datetime.now(self.MARKET_TZ)

        from services.institutional_stock_rating import load_snapshot, scanner_rating
        from services.trading_calendar import latest_completed_session

        institutional = load_snapshot(self)

        results: list[dict[str, Any]] = []
        for symbol, raw, failure in scan_candles(
            self.market_data,
            requested,
            period="5y"
            if is_netvol or vwma_yearly or (shared_annual and profile.interval == "1d")
            else resolved_period,
            interval="1d" if is_netvol else profile.interval,
        ):
            if raw is None:
                results.append(
                    self._scan_error(
                        symbol=symbol,
                        mode=profile.mode,
                        interval=profile.interval,
                        unavailable=True,
                        provider_failure=failure,
                    )
                )
                if progress:
                    progress("scan", len(results))
                continue

            try:
                completed = self._completed_bars(
                    raw,
                    interval="1d" if is_netvol else profile.interval,
                    now=observed_now,
                )
                if len(completed) < 60:
                    raise TechnicalTradingValidationError(
                        "At least 60 completed candles are required"
                    )
                if is_netvol:
                    frame = netvol.prepare(
                        completed,
                        weekly=weekly_netvol,
                        now=observed_now,
                        strategy_id=strategy_id,
                        yearly=core_netvol,
                    )
                elif is_expansion:
                    frame = expansion.prepare(completed, strategy_id)
                elif vwma_yearly:
                    from scanner.vwma_yearly import prepare_daily

                    frame = prepare_daily(completed, now=observed_now)
                    from scanner import positional_core

                    if positional_core.research_key(strategy_id):
                        from scanner.vwma_yearly import prior_volume

                        frame = prior_volume(frame)
                    if pd.isna(frame["FIB_YEAR_P"].iloc[-1]):
                        raise TechnicalTradingValidationError(
                            "Complete prior-year Fibonacci history is required"
                        )
                else:
                    frame = self.indicators.calculate(completed.copy())
                    if shared_annual:
                        frame = (
                            self.yearly_references.enrich_approved
                            if approved
                            else self.yearly_references.enrich
                        )(
                            frame,
                            market_data=self.market_data,
                            symbol=symbol,
                            interval=profile.interval,
                            now=observed_now,
                        )
                signal = (
                    netvol.signal(
                        frame,
                        weekly=weekly_netvol,
                        tick=tick_size,
                        strategy_id=strategy_id,
                        yearly=core_netvol,
                    )
                    if is_netvol
                    else expansion.evaluate(
                        frame.iloc[-2], frame.iloc[-1], strategy_id, tick_size
                    )
                    if is_expansion
                    else latest_signal(frame, profile)
                    if strategy_id is None
                    else workspace_signal(
                        frame,
                        profile,
                        strategy_id,
                        liquidity_confirmation=liquidity_confirmation,
                        tick_size=tick_size,
                        horizon=horizon,
                    )
                )
                risk = signal["risk"]
                block_reason = self._execution_block_reason(
                    completed if is_netvol else frame,
                    mode=profile.mode,
                    now=observed_now,
                )
                data_block_reason = block_reason
                if (
                    is_netvol
                    or is_expansion
                    or vwma_yearly
                    or shared_annual
                    or strategy_id in EMA_PIVOT_SETUPS
                ):
                    block_reason = "research_next_candle_execution_not_paper_enabled"
                eligible = bool(
                    signal["signal"] in {"BUY", "SELL"}
                    and risk.get("entry")
                    and risk.get("stoploss")
                    and risk.get("target2")
                    and block_reason is None
                )
                results.append(
                    {
                        "symbol": symbol,
                        "data_source": (
                            getattr(self.market_data, "last_provider", {}).get(symbol)
                            if isinstance(
                                getattr(self.market_data, "last_provider", None), dict
                            )
                            else None
                        )
                        or "configured_market_data_provider",
                        **(
                            {
                                "_report_evidence": capture_report_evidence(
                                    frame,
                                    horizon=horizon
                                    or (
                                        "long_term"
                                        if profile.mode == "positional"
                                        else "short_term"
                                    ),
                                    now=observed_now,
                                )
                            }
                            if include_report_evidence
                            else {}
                        ),
                        "mode": profile.mode,
                        "interval": profile.interval,
                        "bar_at": self._date_label(frame.index[-1]),
                        "close": number(frame["close"].iloc[-1]),
                        "signal": signal["signal"],
                        "side": "SHORT"
                        if registered_strategy
                        and registered_strategy.get("direction") == "SHORT"
                        and (not approved or profile.mode == "intraday")
                        else "LONG",
                        "score": signal["score"],
                        "confidence": signal["confidence"],
                        "trigger": signal["trigger"],
                        "execution_eligible": eligible,
                        "execution_blocked_reason": block_reason,
                        "entry": risk.get("entry"),
                        "stoploss": risk.get("stoploss"),
                        "target2": risk.get("target2"),
                        "reward_risk": risk.get("reward_risk"),
                        "technical_evidence": signal["evidence"],
                        "indicators": signal["indicators"],
                        "entry_state": signal.get("entry_state"),
                        "entry_plan": signal.get("entry_plan"),
                        "signal_semantics": signal.get("signal_semantics"),
                        **(
                            {
                                "exit_signal_close": number(frame["close"].iloc[-1]),
                                "exit_order_type": "NEXT_CANDLE_OPEN",
                                "exit_trigger_rule": signal.get("exit_trigger_rule")
                                or signal.get("trigger"),
                            }
                            if signal["signal"] == "EXIT"
                            else {}
                        ),
                        "research_setup": is_netvol
                        or is_expansion
                        or vwma_yearly
                        or shared_annual
                        or strategy_id in EMA_PIVOT_SETUPS,
                        "fundamentals_used": False,
                        "data_status": "STALE"
                        if data_block_reason == "stale_candles"
                        else "WARMING_UP"
                        if signal["evidence"].get("native_indicator_warmup") is False
                        else "READY",
                        "data_code": "CANDLES_STALE"
                        if data_block_reason == "stale_candles"
                        else "DAILY_WARMUP_NOT_READY"
                        if signal["evidence"].get("native_indicator_warmup") is False
                        else None,
                        "data_reason": (
                            "Latest completed session is missing: expected "
                            + latest_completed_session(observed_now).isoformat()
                            + "; received "
                            + self._date_label(frame.index[-1])
                        )
                        if data_block_reason == "stale_candles"
                        else "More completed candles are required"
                        if signal["evidence"].get("native_indicator_warmup") is False
                        else None,
                        "institutional_rating": scanner_rating(
                            institutional.get(symbol),
                            frame,
                            horizon="long_term"
                            if profile.mode == "positional"
                            else "short_term",
                            now=observed_now,
                        )
                        if profile.interval == "1d"
                        else None,
                    }
                )
            except Exception as exc:
                results.append(
                    self._scan_error(
                        symbol=symbol,
                        mode=profile.mode,
                        interval=profile.interval,
                        error=exc,
                    )
                )

            if progress:
                progress("scan", len(results))

        ranked = sorted(
            [item for item in results if item.get("signal") != "ERROR"],
            key=lambda item: (
                bool(item.get("execution_eligible")),
                float(item.get("score") or 0.0),
            ),
            reverse=True,
        )
        candidates = [item for item in ranked if item.get("execution_eligible")][:top_n]

        paper_candidates = []
        for item in candidates:
            paper_candidates.append(
                {
                    "symbol": item["symbol"],
                    "execution_eligible": True,
                    "ranking_score": item["score"],
                    "confidence": item["confidence"],
                    "signal": {
                        "signal": item["signal"],
                        "overall_score": item["score"],
                        "confidence": item["confidence"],
                        "entry": item["entry"],
                        "stoploss": item["stoploss"],
                        "target2": item["target2"],
                    },
                    "technical_mode": profile.mode,
                    "technical_trigger": item.get("trigger"),
                }
            )

        paper_result: dict[str, Any]
        if not notify_paper:
            paper_result = {
                "status": "read_only_report",
                "opened": [],
                "broker_orders_allowed": False,
            }
        elif self.paper_auto_entry is None:
            paper_result = {
                "status": "unavailable",
                "opened": [],
                "reason": "paper_auto_entry_service_unavailable",
            }
        else:
            paper_result = self.paper_auto_entry.process_scan(
                {
                    "outcome": "completed",
                    "top_picks": paper_candidates,
                    "execution_top_picks": paper_candidates,
                },
                run_id=run_id,
                execute_requested=bool(execute_paper),
                continuation=False,
                now=now,
            )

        from scanner.approved_strategies import VERSION as APPROVED_VERSION
        from scanner.strategy_registry import REGISTRY_VERSION

        policy_version = (
            expansion.VERSION
            if is_expansion
            else APPROVED_VERSION
            if approved
            else None
        )
        for item in results:
            item["exit_policy_version"] = policy_version
            item["registry_version"] = REGISTRY_VERSION
        return {
            "status": "completed",
            "run_id": run_id,
            "mode": profile.mode,
            "registry_version": REGISTRY_VERSION,
            "exit_policy_version": policy_version,
            "strategy_id": strategy_id,
            "strategy_name": registered_strategy["name"]
            if registered_strategy
            else "Technical Momentum",
            "period": resolved_period,
            "interval": profile.interval,
            "requested_symbols": len(requested),
            "completed_symbols": sum(
                1 for item in results if item.get("signal") != "ERROR"
            ),
            "error_symbols": sum(
                1 for item in results if item.get("signal") == "ERROR"
            ),
            "buy_candidates": sum(item["signal"] == "BUY" for item in candidates),
            "sell_candidates": sum(item["signal"] == "SELL" for item in candidates),
            "entry_candidates": len(candidates),
            "armed_setups": sum(item.get("entry_state") == "ARMED" for item in ranked),
            "results": ranked
            + [item for item in results if item.get("signal") == "ERROR"],
            "top_picks": candidates,
            "paper": paper_result,
            "provider_observation": self._provider_observation(requested),
            "safety": {
                "fundamentals_used": False,
                "broker_orders_allowed": False,
                "paper_execution_requested": bool(execute_paper),
                "paper_risk_governance_reused": True,
            },
        }

    def backtest(
        self,
        *,
        symbol: str,
        mode: str,
        strategy_id: str | None = None,
        period: str | None = None,
        capital: float = 100_000.0,
        cost_bps: float = 0.0,
        slippage_bps: float = 0.0,
        run_id: str | None = None,
        now: datetime | None = None,
        liquidity_confirmation: bool = False,
        tick_size: float = 0.05,
        short_borrow_available: bool = False,
    ) -> dict[str, Any]:
        from scanner.annual_exit_policy import AFFECTED
        from scanner.expansion_setups import SETUPS
        from scanner.vwma_yearly import STRATEGY_ID as VWMA_YEARLY_ID
        from scanner.weekly_floor import STRATEGY_ID as WEEKLY_FLOOR_ID

        if strategy_id in AFFECTED | {WEEKLY_FLOOR_ID, VWMA_YEARLY_ID} | SETUPS.keys():
            from services.portfolio_backtest_service import PortfolioBacktestService

            if capital != 100_000.0:
                raise TechnicalTradingValidationError(
                    "Dedicated research uses the shared INR100000 account policy"
                )
            return PortfolioBacktestService(self).run(
                symbols=[symbol],
                mode=mode,
                strategy_id=strategy_id,
                period=period,
                cost_bps=cost_bps,
                slippage_bps=slippage_bps,
                run_id=run_id,
                now=now,
                tick_size=tick_size,
                liquidity_confirmation=liquidity_confirmation,
            )
        profile, resolved_period = self._period(mode, period)
        try:
            registered_strategy = validate_workspace_strategy(mode, strategy_id)
        except ValueError:
            raise TechnicalTradingValidationError(
                "Choose a supported scanner strategy for this timeframe"
            ) from None

        if (
            strategy_id in EMA_PIVOT_SETUPS
            and EMA_PIVOT_SETUPS[strategy_id].direction == -1
            and not short_borrow_available
        ):
            raise TechnicalTradingValidationError(
                "Short research backtests require an explicit "
                "available-borrow assumption"
            )

        symbol = self._symbol(symbol)
        capital = self._number(
            "capital",
            capital,
            minimum=1_000.0,
            maximum=1_000_000_000.0,
        )
        cost_bps = self._number(
            "cost_bps",
            cost_bps,
            minimum=0.0,
            maximum=1_000.0,
        )
        slippage_bps = self._number(
            "slippage_bps",
            slippage_bps,
            minimum=0.0,
            maximum=1_000.0,
        )
        run_id = str(run_id or "").strip() or f"tech-bt-{uuid4().hex}"
        if self.repository.by_run_id(run_id) is not None:
            raise TechnicalTradingValidationError("backtest run_id already exists")

        begin = getattr(self.market_data, "begin_observation", None)
        if callable(begin):
            begin()

        raw = self.market_data.candles(
            symbol,
            period=resolved_period,
            interval=profile.interval,
        )
        completed = self._completed_bars(
            raw,
            interval=profile.interval,
            now=now,
        )
        if len(completed) < 60:
            raise TechnicalTradingValidationError(
                "Backtest requires at least 60 completed candles"
            )
        frame = self.indicators.calculate(completed.copy())

        def entry_rule(
            previous: pd.Series,
            current: pd.Series,
        ) -> dict[str, Any] | None:
            if profile.mode == "intraday" and not self._intraday_entry_window_open(
                current
            ):
                return None
            return entry_decision(previous, current, profile)

        def exit_rule(
            previous: pd.Series,
            current: pd.Series,
        ) -> dict[str, Any] | None:
            return exit_decision(previous, current, profile)

        if strategy_id is None:
            simulation = TechnicalRealisticBacktestEngine(
                TechnicalRealisticConfig(
                    initial_capital=capital,
                    cost_bps=cost_bps,
                    slippage_bps=slippage_bps,
                    force_final_exit=True,
                    same_bar_priority="stop",
                    intraday_exit_hour=15,
                    intraday_exit_minute=0,
                )
            ).run(
                frame,
                entry_rule=entry_rule,
                exit_rule=exit_rule,
                mode=profile.mode,
            )

        else:
            from backtest.multi_strategy_backtest_engine import (
                MultiStrategyBacktestEngine,
            )

            simulation = MultiStrategyBacktestEngine().run(
                frame,
                strategy_id=strategy_id,
                mode=profile.mode,
                interval=profile.interval,
                initial_capital=capital,
                cost_bps=cost_bps,
                slippage_bps=slippage_bps,
                **(
                    {
                        "liquidity_confirmation": liquidity_confirmation,
                        "tick_size": tick_size,
                        "short_borrow_available": short_borrow_available,
                    }
                    if strategy_id in EMA_PIVOT_SETUPS
                    else {}
                ),
            )

        metrics = simulation.metrics
        strategy_name = (
            registered_strategy["name"]
            if registered_strategy
            else f"TECHNICAL_{profile.mode.upper()}"
        )
        strategy_version = self.VERSION
        created_at = self._timestamp()
        result = {
            "status": "completed",
            "run_id": run_id,
            "engine": {
                "name": "TechnicalRealisticBacktestEngine",
                "version": TechnicalRealisticBacktestEngine.ENGINE_VERSION,
                "execution_model": (TechnicalRealisticBacktestEngine.EXECUTION_MODEL),
                "position_sizing": (TechnicalRealisticBacktestEngine.POSITION_SIZING),
            },
            "strategy_id": strategy_id,
            "strategy": {
                **(registered_strategy or {}),
                "name": strategy_name,
                "version": strategy_version,
                "technical_only": True,
                "mode": profile.mode,
                "entry_score": profile.entry_score if strategy_id is None else None,
                "exit_score": profile.exit_score if strategy_id is None else None,
                "stop_atr_reference": profile.stop_atr,
                "reward_risk_reference": (1.5 if mode == "intraday" else 2.0)
                if strategy_id
                else profile.reward_risk,
            },
            "symbol": symbol,
            "period": resolved_period,
            "interval": profile.interval,
            "start_date": self._date_label(frame.index[0]),
            "end_date": self._date_label(frame.index[-1]),
            "bars": len(frame),
            "metrics": metrics,
            "trades": simulation.trades,
            "equity_curve": simulation.equity_curve,
            "provider_observation": self._provider_observation([symbol]),
            "parameters": {
                "strategy_id": strategy_id,
                "capital": round(capital, 2),
                "cost_bps": round(cost_bps, 4),
                "slippage_bps": round(slippage_bps, 4),
                "mode": profile.mode,
                "period": resolved_period,
                "interval": profile.interval,
                "entry_score": profile.entry_score if strategy_id is None else None,
                "score_model": "passed_strategy_checks"
                if strategy_id
                else "weighted_technical_score",
                "atr_bracket_execution": True,
                "same_bar_priority": "stop",
                "intraday_forced_session_exit": (profile.mode == "intraday"),
                "intraday_forced_exit_ist": (
                    "15:00" if profile.mode == "intraday" else None
                ),
            },
            "created_at": created_at,
            "safety": {
                "historical_simulation_only": True,
                "fundamentals_used": False,
                "broker_orders_allowed": False,
                "paper_orders_created": False,
            },
        }

        if strategy_id in EMA_PIVOT_SETUPS:
            from backtest.ema_pivot_engine import EmaPivotBacktestEngine

            result["engine"] = {
                "name": "EmaPivotBacktestEngine",
                "version": EmaPivotBacktestEngine.VERSION,
            }
            result["parameters"].update(
                {
                    "entry_fill": "next_candle_only_strict_breakout_trigger",
                    "risk_fraction": 0.005,
                    "liquidity_confirmation": liquidity_confirmation,
                    "tick_size_assumption": tick_size,
                    "short_borrow_assumed": short_borrow_available,
                    "partial_exits": True,
                    "trailing_stop_updates": "completed_candle_next_bar_active",
                    "event_timestamps": "candle_start_ist_intrabar_sequence_unknown",
                }
            )
            setup = EMA_PIVOT_SETUPS[strategy_id]
            for trade in simulation.trades:
                trade["symbol"] = symbol
                for leg in trade["exit_legs"]:
                    leg["symbol"] = symbol
            result["strategy"].update(
                {
                    "stop_atr_reference": setup.stop_atr,
                    "reward_risk_reference": setup.final_r,
                    "version": EmaPivotBacktestEngine.VERSION,
                }
            )
            result["exit_fills"] = [
                leg for trade in simulation.trades for leg in trade["exit_legs"]
            ]

        self.repository.save(
            {
                "run_id": run_id,
                "strategy_name": strategy_name,
                "strategy_version": result["strategy"]["version"],
                "status": "completed",
                "symbol": symbol,
                "timeframe": profile.interval,
                "start_date": result["start_date"],
                "end_date": result["end_date"],
                "total_trades": metrics["total_trades"],
                "win_rate": metrics["win_rate"],
                "net_profit": metrics["net_profit"],
                "max_drawdown": metrics["max_drawdown_pct"],
                "sharpe_ratio": metrics["sharpe_ratio"],
                "initial_capital": metrics["initial_capital"],
                "final_capital": metrics["final_capital"],
                "return_pct": metrics["return_pct"],
                "buy_hold_return_pct": metrics["buy_hold_return_pct"],
                "profit_factor": metrics["profit_factor"],
                "expectancy": metrics["expectancy"],
                "exposure_pct": metrics["exposure_pct"],
                "cost_bps": cost_bps,
                "slippage_bps": slippage_bps,
                "parameters": result["parameters"],
                "result": result,
                "created_at": created_at,
            }
        )
        return result

    def close(self) -> None:
        if self._owns_repository:
            self.repository.close()


__all__ = ["TechnicalTradingService", "TechnicalTradingValidationError"]
