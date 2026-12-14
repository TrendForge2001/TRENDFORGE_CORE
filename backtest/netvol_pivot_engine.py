"""Use native Net Volume signals and observed daily prices for historical fills."""

import pandas as pd

from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
from scanner import netvol_ema_rsi_pivot as rules
from scanner.weekly_floor import daily_history

_SIGNAL_FIELDS = ("close", "low", *rules.INDICATORS)


def prepare_execution(frame, *, weekly, now, strategy_id=rules.STRATEGY_ID):
    signals = rules.prepare(frame, weekly=weekly, now=now, strategy_id=strategy_id)
    daily = daily_history(frame, now=now)
    if weekly:
        # A completed week can only generate an order for the next observed
        # session, which follows the calendar-week boundary.
        stamp = pd.Series(daily.index, index=daily.index)
        sessions = stamp.groupby(
            daily.index.tz_localize(None).to_period("W-SUN")
        ).last()
        signals = signals.copy()
        signals.index = sessions.reindex(
            signals.index.tz_localize(None).to_period("W-SUN")
        ).array
    inputs = signals[["close", "low", *rules.indicator_keys(strategy_id)]].add_prefix(
        "signal_"
    )
    inputs["prior_signal_close"] = signals["close"].shift()
    inputs["prior_signal_rsi"] = signals["RSI_WILDER_14"].shift()
    return daily.join(inputs)


class NetVolumePivotBacktestEngine(VwmaYearlyBacktestEngine):
    VERSION = "net-volume-pivot-backtest-v5-shared-fixed-allocation"
    net_volume = True
    resting_stop = True

    def validate(self, strategy_id, mode, interval, frames):
        if strategy_id not in rules.STRATEGY_IDS or (mode, interval) not in {
            ("swing", "1d"),
            ("positional", "1wk"),
        }:
            raise ValueError(
                "Net Volume requires daily swing or weekly positional signals"
            )

    def indicator_keys(self, strategy_id):
        return (
            *(
                "signal_" + name
                for name in ("close", "low", *rules.indicator_keys(strategy_id))
            ),
            "prior_signal_close",
            "prior_signal_rsi",
        )

    def evaluate_pair(self, previous, row, context, strategy_id):
        from scanner.portfolio_policy import number

        if number(row.get("prior_signal_close")) is None:
            return {"signal": "WAIT"}
        native = {
            name: row["signal_" + name]
            for name in ("close", "low", *rules.indicator_keys(strategy_id))
        }
        prior = {
            "close": row["prior_signal_close"],
            "RSI_WILDER_14": row["prior_signal_rsi"],
        }
        result = rules.signal_rows(
            prior,
            native,
            weekly=context.mode == "positional",
            tick=context.tick_size,
            strategy_id=strategy_id,
        )
        return {
            **result,
            "checks": result["evidence"],
            "entry_state": "ARMED" if result["signal"] == "BUY" else "WAIT",
        }

    def fill_plan(self, strategy_id, candidate, tick, fill, context):
        plan = rules.fill_plan(
            candidate["entry_plan"],
            fill,
            candidate["signal_row"][f"signal_EMA_{rules.parameters(strategy_id)[0]}"],
            weekly=context.mode == "positional",
        )
        if plan:
            plan["second_target"] = plan["target2"]
            plan["post_partial_stop"] = fill * rules.PARTIAL_STOP_MULTIPLIER
        return plan
