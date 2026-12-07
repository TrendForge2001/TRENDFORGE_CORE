"""R72.5.3 realistic backtesting adapter for one registered strategy."""
from __future__ import annotations

from typing import Any

import pandas as pd

from backtest.technical_realistic_engine import (
    TechnicalRealisticBacktestEngine,
    TechnicalRealisticConfig,
    TechnicalRealisticResult,
)
from scanner.ema_pivot_setups import EMA_PIVOT_SETUPS
from scanner.multi_strategy_engine import (
    _EVALUATORS,
    CONFIRMATION_ONLY,
    REVIEW_REQUIRED,
    requires_review,
    EvaluationContext,
    MultiStrategyEngine,
)
from scanner.strategy_registry import get_strategy


class MultiStrategyBacktestEngine:
    """Backtest exactly one standalone executable registered strategy.

    Indicator columns must already be present in the frame. Strategy decisions
    are evaluated using the same R72.5.2 engine used by the live scanner.
    """

    VERSION = "R72.5.3-v1"

    def __init__(
        self,
        *,
        strategy_engine: MultiStrategyEngine | None = None,
    ) -> None:
        self.strategy_engine = strategy_engine or MultiStrategyEngine()

    @staticmethod
    def _pair(previous: pd.Series, current: pd.Series) -> pd.DataFrame:
        frame = pd.DataFrame([previous.to_dict(), current.to_dict()])
        frame.index = pd.Index([previous.name, current.name])
        return frame

    def _evaluation(
        self,
        previous: pd.Series,
        current: pd.Series,
        *,
        strategy_id: str,
        mode: str,
        interval: str,
    ) -> dict[str, Any]:
        result = self.strategy_engine.evaluate(
            self._pair(previous, current),
            mode=mode,
            interval=interval,
            source="all",
            strategy_ids=[strategy_id],
        )
        rows = result.get("evaluations") or []
        if len(rows) != 1:
            raise RuntimeError(
                f"Expected one strategy evaluation for {strategy_id}"
            )
        return dict(rows[0])

    def validate_strategy(
        self,
        strategy_id: str,
        *,
        mode: str,
    ) -> dict[str, Any]:
        strategy = get_strategy(strategy_id)
        if mode not in (strategy.get("modes") or []):
            raise ValueError(
                f"{strategy_id} is not registered for mode {mode}"
            )
        if requires_review(strategy_id):
            raise ValueError(
                f"{strategy_id} requires notebook-rule review before backtesting"
            )
        from scanner.annual_exit_policy import EXIT_ONLY
        from scanner.approved_strategies import active, exit_only

        if strategy_id in EXIT_ONLY and (not active(strategy_id) or exit_only(strategy_id, mode)):
            raise ValueError(f"{strategy_id} is exit-only; choose a long entry strategy for standalone backtesting")
        if strategy_id in CONFIRMATION_ONLY:
            raise ValueError(
                f"{strategy_id} is confirmation-only and cannot be backtested standalone"
            )
        readiness = self.strategy_engine.readiness()
        executable = set(readiness.get("executable_strategy_ids") or [])
        if strategy_id not in executable:
            raise ValueError(
                f"{strategy_id} does not have a deterministic R72.5.2 evaluator"
            )
        return strategy

    def run(
        self,
        frame: pd.DataFrame,
        *,
        strategy_id: str,
        mode: str,
        interval: str,
        initial_capital: float = 100_000.0,
        cost_bps: float = 0.0,
        slippage_bps: float = 0.0,
        liquidity_confirmation: bool = False,
        tick_size: float = 0.05,
        short_borrow_available: bool = False,
        horizon: str | None = None,
        admission_policy=None,
        signal_context=None,
        execution_sessions=None,
        evaluation_start=None,
        loss_control_profile="auto",
    ) -> TechnicalRealisticResult:
        mode_key = str(mode or "").strip().lower()
        interval_key = str(interval or "").strip().lower()
        definition = self.validate_strategy(strategy_id, mode=mode_key)
        from scanner.strategy_scope import require_entry_scope

        require_entry_scope(strategy_id, mode=mode_key, horizon=horizon, allow_research=True)
        if interval_key not in definition["intervals"]:
            raise ValueError("Strategy candle interval mismatch")
        from scanner.annual_exit_policy import AFFECTED
        from scanner.approved_strategies import active

        if active(strategy_id):
            from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine

            result = ApprovedStrategyBacktestEngine().run(
                {"STOCK": frame}, strategy_id=strategy_id, mode=mode_key, interval=interval_key,
                initial_capital=initial_capital, cost_bps=cost_bps, slippage_bps=slippage_bps,
                liquidity_confirmation=liquidity_confirmation, tick_size=tick_size,
                short_borrow_available=short_borrow_available, horizon=horizon,
                admission_policy=admission_policy, signal_context=signal_context,
                execution_sessions=execution_sessions,
                evaluation_start=evaluation_start,
                loss_control_profile=loss_control_profile,
            )
            metrics = result["metrics"]
            metrics.update(sharpe_ratio=None, buy_hold_return_pct=(float(frame.iloc[-1]["close"])/float(frame.iloc[0]["close"])-1)*100,
                           expectancy=metrics["net_profit"]/len(result["trades"]) if result["trades"] else 0,
                           exposure_pct=sum(p["open_positions"] > 0 for p in result["equity_curve"])/len(result["equity_curve"])*100)
            return TechnicalRealisticResult(trades=result["trades"], equity_curve=result["equity_curve"], metrics=metrics)

        if strategy_id in AFFECTED:
            from backtest.annual_exit_engine import AnnualExitBacktestEngine

            result = AnnualExitBacktestEngine(strategy_engine=self.strategy_engine).run(
                {"STOCK": frame}, strategy_id=strategy_id, mode=mode_key,
                interval=interval_key, initial_capital=initial_capital,
                cost_bps=cost_bps, slippage_bps=slippage_bps,
                liquidity_confirmation=liquidity_confirmation, tick_size=tick_size,
            )
            metrics = result["metrics"]
            metrics.update({
                "sharpe_ratio": None,
                "buy_hold_return_pct": (float(frame.iloc[-1]["close"]) / float(frame.iloc[0]["close"]) - 1) * 100,
                "expectancy": metrics["net_profit"] / len(result["trades"]) if result["trades"] else 0,
                "exposure_pct": sum(point["open_positions"] > 0 for point in result["equity_curve"]) / len(result["equity_curve"]) * 100,
            })
            return TechnicalRealisticResult(trades=result["trades"], equity_curve=result["equity_curve"], metrics=metrics)

        if strategy_id in EMA_PIVOT_SETUPS:
            from backtest.ema_pivot_engine import EmaPivotBacktestEngine
            result = EmaPivotBacktestEngine(strategy_engine=self.strategy_engine).run(
                {"STOCK": frame}, strategy_id=strategy_id, mode=mode_key,
                interval=interval_key, initial_capital=initial_capital,
                cost_bps=cost_bps, slippage_bps=slippage_bps,
                liquidity_confirmation=liquidity_confirmation, tick_size=tick_size,
                short_borrow_available=short_borrow_available,
            )
            metrics = result["metrics"]
            metrics.update({
                "sharpe_ratio": None,
                "buy_hold_return_pct": (float(frame.iloc[-1]["close"]) / float(frame.iloc[0]["close"]) - 1) * 100,
                "expectancy": metrics["net_profit"] / len(result["trades"]) if result["trades"] else 0,
                "exposure_pct": sum(point["open_positions"] > 0 for point in result["equity_curve"]) / len(result["equity_curve"]) * 100,
            })
            return TechnicalRealisticResult(trades=result["trades"], equity_curve=result["equity_curve"], metrics=metrics)

        # Registry and interval admission above apply once to this simulation.
        from scanner.vwma_yearly import STRATEGY_ID as VWMA_YEARLY_ID

        if strategy_id == VWMA_YEARLY_ID:
            from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
            from scanner.vwma_yearly import add_indicators

            prepared = frame if all(key in frame for key in definition["indicators"]) else add_indicators(frame)
            result = VwmaYearlyBacktestEngine(strategy_engine=self.strategy_engine).run(
                {"STOCK": prepared}, strategy_id=strategy_id, mode=mode_key,
                interval=interval_key, initial_capital=initial_capital,
                cost_bps=cost_bps, slippage_bps=slippage_bps, tick_size=tick_size,
            )
            metrics = result["metrics"]
            metrics.update({
                "sharpe_ratio": None,
                "buy_hold_return_pct": (float(frame.iloc[-1]["close"]) / float(frame.iloc[0]["close"]) - 1) * 100,
                "expectancy": metrics["net_profit"] / len(result["trades"]) if result["trades"] else 0,
                "exposure_pct": sum(point["open_positions"] > 0 for point in result["equity_curve"]) / len(result["equity_curve"]) * 100,
            })
            return TechnicalRealisticResult(trades=result["trades"], equity_curve=result["equity_curve"], metrics=metrics)

        # Built-in evaluators consume the same two completed indicator rows;
        # custom strategy engines retain their public DataFrame interface.
        direct = type(self.strategy_engine) is MultiStrategyEngine
        if direct:
            evaluate_pair = _EVALUATORS[strategy_id]
            context = EvaluationContext(mode=mode_key, interval=interval_key)

            def evaluate(previous, current):
                return evaluate_pair(previous, current, context)
        else:
            def evaluate(previous, current):
                return self._evaluation(
                    previous, current, strategy_id=strategy_id,
                    mode=mode_key, interval=interval_key,
                )

        def entry_rule(previous: pd.Series, current: pd.Series):
            row = evaluate(previous, current)
            if (
                row.get("status") == "evaluated"
                and row.get("signal") == ("SELL" if definition.get("direction") == "SHORT" else "BUY")
            ):
                risk = dict(row.get("risk") or {})
                if (
                    risk.get("entry") is not None
                    and risk.get("stoploss") is not None
                ):
                    return {
                        "signal": row["signal"],
                        "strategy_id": strategy_id,
                        "entry": risk.get("entry"),
                        "stoploss": risk.get("stoploss"),
                        "target2": risk.get("target2"),
                        "reward_risk": risk.get("reward_risk") or 2.0,
                    }
            return None

        def exit_rule(previous: pd.Series, current: pd.Series):
            row = evaluate(previous, current)
            if (
                row.get("status") == "evaluated"
                and row.get("signal") == "EXIT"
            ):
                return {
                    "signal": "EXIT",
                    "strategy_id": strategy_id,
                    "reason": "STRATEGY_EXIT",
                }
            return None

        engine = TechnicalRealisticBacktestEngine(
            TechnicalRealisticConfig(
                initial_capital=float(initial_capital),
                cost_bps=float(cost_bps),
                slippage_bps=float(slippage_bps),
                force_final_exit=True,
                same_bar_priority="stop",
                intraday_exit_hour=15,
                intraday_exit_minute=0,
            )
        )
        return engine.run(
            frame,
            entry_rule=entry_rule,
            exit_rule=exit_rule,
            mode=mode_key,
            _mapping_rows=direct,
        )

    def readiness(self) -> dict[str, Any]:
        from scanner.annual_exit_policy import EXIT_ONLY

        from scanner.approved_strategies import active, exit_only

        reviews = {key for key in REVIEW_REQUIRED if requires_review(key)}
        exits = {
            key for key in EXIT_ONLY
            if not active(key)
            or all(exit_only(key, mode) for mode in get_strategy(key)["modes"])
        }
        strategy_readiness = self.strategy_engine.readiness()
        return {
            "status": "ready",
            "version": self.VERSION,
            "execution_engine": {
                "name": "TechnicalRealisticBacktestEngine",
                "version": TechnicalRealisticBacktestEngine.ENGINE_VERSION,
                "execution_model": TechnicalRealisticBacktestEngine.EXECUTION_MODEL,
                "same_bar_priority": "stop",
                "intraday_forced_exit_ist": "15:00",
                "position_sizing": TechnicalRealisticBacktestEngine.POSITION_SIZING,
            },
            "backtestable_strategy_ids": sorted(
                set(strategy_readiness.get("executable_strategy_ids") or [])
                - reviews
                - set(CONFIRMATION_ONLY)
                - exits
            ),
            "excluded_review_required": sorted(reviews),
            "excluded_confirmation_only": sorted(CONFIRMATION_ONLY),
            "excluded_exit_only": sorted(exits),
            "paper_orders_created": False,
            "broker_orders_allowed": False,
        }


__all__ = ["MultiStrategyBacktestEngine"]
