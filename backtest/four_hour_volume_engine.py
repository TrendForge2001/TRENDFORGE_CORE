"""Replay completed opening-block signals and observed next-candle fills."""

from datetime import time

import pandas as pd

from backtest.vwma_yearly_engine import VwmaYearlyBacktestEngine
from indicators.approved_strategies import reference_maps
from scanner.four_hour_volume import (
    VOLUME_STRATEGIES,
    breakout,
    next_candle_plan,
    opening_blocks,
)
from scanner.portfolio_policy import number

VERSION = "four-hour-volume-backtest-v1"
PIVOTS = ("P", "S1", "S2", "S3", "R1", "R2", "R3")
KEYS = ("volume_multiple", "entry_pivot", *PIVOTS)


def prepare(intraday, daily, *, now, cutoff):
    blocks = opening_blocks(intraday, now)
    monthly = reference_maps(daily)["MONTH"]
    frame = intraday.loc[
        intraday.index >= cutoff, ["open", "high", "low", "close", "volume"]
    ].copy()
    for key in KEYS:
        frame[key] = float("nan")
    for index in range(20, len(blocks)):
        start = blocks.index[index]
        signal_bar = start + pd.Timedelta(minutes=225)
        if signal_bar not in frame.index:
            continue
        month = start.tz_localize(None).to_period("M")
        levels = monthly.get(month.ordinal - 1, {})
        signal = breakout(
            blocks.iloc[index - 20 : index + 1],
            {key: levels.get(key) for key in PIVOTS},
        )
        if signal:
            frame.loc[signal_bar, list(KEYS)] = [
                signal["volume_multiple"],
                signal["entry_pivot"],
                *(levels.get(key) for key in PIVOTS),
            ]
    return frame


class FourHourVolumeBacktestEngine(VwmaYearlyBacktestEngine):
    VERSION = VERSION
    resting_stop = True
    final_target_reason = "PIVOT_TARGET"

    def validate(self, strategy_id, mode, interval, frames):
        if strategy_id not in VOLUME_STRATEGIES or (mode, interval) != ("swing", "15m"):
            raise ValueError(
                "Four-hour volume replay requires completed 15-minute bars"
            )

    def indicator_keys(self, strategy_id):
        return KEYS

    def stop_derivation(self, strategy_id):
        return "one_tick_below_breakout_pivot"

    def evaluate_pair(self, previous, row, context, strategy_id):
        multiple = number(row.get("volume_multiple"))
        if multiple is None or multiple < VOLUME_STRATEGIES[strategy_id]:
            return {"signal": "WAIT"}
        return {
            "signal": "BUY",
            "entry_state": "ARMED",
            "score": multiple,
            "checks": {"completed_volume_breakout": True},
        }

    def entry_raw(self, candidate, row, stamp, mode):
        signal_bar = pd.Timestamp(candidate["entry_signal_at"])
        if stamp.time() != time(13, 15) or stamp - signal_bar != pd.Timedelta(
            minutes=15
        ):
            return None
        return float(row["open"])

    def fill_plan(self, strategy_id, candidate, tick, fill, context):
        row = candidate["signal_row"]
        signal_bar = pd.Timestamp(candidate["entry_signal_at"])
        pivots = {
            key: value for key in PIVOTS if (value := number(row.get(key))) is not None
        }
        plan = next_candle_plan(
            {
                "signal_at": signal_bar.isoformat(),
                "entry_pivot": row["entry_pivot"],
                "pivots": sorted(set(pivots.values())),
            },
            fill,
            signal_bar + pd.Timedelta(minutes=15),
            tick=tick,
        )
        if not plan:
            return {}
        risk = fill - plan["stoploss"]
        reward = (plan["target2"] - fill) / risk
        if reward + 1e-6 < 2:
            return {}
        return {
            **plan,
            "partial_target": None,
            "second_target": plan["target2"],
            "pivot_levels": pivots,
            "risk_per_share": risk,
            "reward_risk": reward,
            "risk_reward": f"1:{reward:.2f}",
        }

    def fill_rejection_reason(self, strategy_id, candidate, fill, tick, mode):
        return "next_open_has_no_valid_pivot_bracket_or_2r"
