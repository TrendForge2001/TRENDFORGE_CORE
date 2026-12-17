"""Historical execution for daily scanner expansion proposals."""

from backtest import expansion_risk_profile as research
from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
from scanner import expansion_setups as setups


class ExpansionBacktestEngine(VwmaYearlyBacktestEngine):
    VERSION = research.VERSION
    position_limit = 5
    fixed_allocation_supported = True
    resting_stop = True
    final_target_reason = "STRATEGY_TARGET"

    def run(self, frames, **kwargs):
        key = kwargs["strategy_id"]
        defaults = research.settings(key)
        for name in (
            "max_positions",
            "risk_fraction",
            "max_position_fraction",
            "allocation_per_trade",
        ):
            if name in defaults:
                kwargs.setdefault(name, defaults[name])
        return super().run(frames, **kwargs)

    def intrabar_stop(self, strategy_id):
        return strategy_id != setups.PIVOT

    def completed_stop_exit(self, strategy_id, row, position):
        if strategy_id == setups.PIVOT and row["close"] <= position["stoploss"]:
            return "DAILY_CLOSE_CONFIRMED_STOP"
        return None

    def validate(self, strategy_id, mode, interval, frames):
        if strategy_id not in setups.SETUPS or (mode, interval) != ("swing", "1d"):
            raise ValueError("Expansion strategies require daily swing candles")

    def indicator_keys(self, strategy_id):
        return (
            (*setups.SETUPS[strategy_id][1], "ATR")
            if strategy_id in research.RISK_SIZED
            else setups.SETUPS[strategy_id][1]
        )

    def evaluate_pair(self, previous, row, context, strategy_id):
        result = setups.evaluate(previous, row, strategy_id, context.tick_size)
        if result["signal"] == "BUY":
            risk = research.plan(row, strategy_id, row["close"], context.tick_size)
            result["checks"]["research_stop_distance"] = bool(risk)
            result.update(
                entry_plan=risk,
                signal="BUY" if risk else "WAIT",
                entry_state="ARMED" if risk else "WAIT",
            )
        return result

    def stop_derivation(self, strategy_id):
        if strategy_id in research.RISK_SIZED:
            return "min_native_distance_2ATR_8pct_entry"
        return (
            "higher_valid_EMA50_or_fill_minus_1_5_ATR"
            if strategy_id == setups.ADX
            else "signal_candle_low"
            if strategy_id == setups.PIVOT
            else "prior_20_session_low_excluding_signal_candle"
        )

    def fill_plan(self, strategy_id, candidate, tick, fill, context):
        return research.plan(candidate["signal_row"], strategy_id, fill, tick)
