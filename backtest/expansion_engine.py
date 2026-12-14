"""Historical execution for daily scanner expansion proposals."""

from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
from scanner import expansion_setups as setups


class ExpansionBacktestEngine(VwmaYearlyBacktestEngine):
    VERSION = "scanner-expansion-daily-v2-shared-fixed-account"
    fixed_allocation_supported = True
    resting_stop = True
    final_target_reason = "STRATEGY_TARGET"

    def validate(self, strategy_id, mode, interval, frames):
        if strategy_id not in setups.SETUPS or (mode, interval) != ("swing", "1d"):
            raise ValueError("Expansion strategies require daily swing candles")

    def indicator_keys(self, strategy_id):
        return setups.SETUPS[strategy_id][1]

    def evaluate_pair(self, previous, row, context, strategy_id):
        return setups.evaluate(previous, row, strategy_id, context.tick_size)

    def stop_derivation(self, strategy_id):
        return (
            "higher_valid_EMA50_or_fill_minus_1_5_ATR"
            if strategy_id == setups.ADX
            else "signal_candle_low"
            if strategy_id == setups.PIVOT
            else "prior_20_session_low_excluding_signal_candle"
        )

    def fill_plan(self, strategy_id, candidate, tick, fill, context):
        return setups.plan(candidate["signal_row"], strategy_id, fill, tick)
