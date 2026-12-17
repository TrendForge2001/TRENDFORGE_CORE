"""Research-only risk/stop experiments; frozen paper v1 plans are unchanged."""

from scanner import expansion_setups as native
from scanner.approved_strategies import tick_price
from scanner.portfolio_policy import number

VERSION = "scanner-expansion-risk-research-v3"
RISK_SIZED = frozenset({native.DONCHIAN, native.MACD})
TARGETED = RISK_SIZED | {native.PIVOT}


def settings(strategy_id):
    if strategy_id in RISK_SIZED:
        return dict(
            max_positions=5,
            risk_fraction=0.01,
            max_position_fraction=0.2,
            allocation_per_trade=None,
            max_sl_dist_pct=0.08,
            atr_multiplier=2.0,
            stop_confirmation="intrabar_resting_stop",
        )
    return dict(
        max_positions=2,
        allocation_per_trade=50000.0,
        min_sl_dist_pct=0.015 if strategy_id == native.PIVOT else None,
        stop_confirmation="completed_daily_close_then_next_open"
        if strategy_id == native.PIVOT
        else "intrabar_resting_stop",
    )


def plan(row, strategy_id, entry, tick):
    result = native.plan(row, strategy_id, entry, tick)
    if not result:
        return {}
    if (
        strategy_id == native.PIVOT
        and (entry - result["stoploss"]) / entry + 1e-10 < 0.015
    ):
        return {}
    if strategy_id in RISK_SIZED:
        atr = number(row.get("ATR"))
        if atr is None or atr <= 0:
            return {}
        distance = min(entry - result["stoploss"], 2 * atr, 0.08 * entry)
        # Round upward so tick rounding cannot widen the maximum distance.
        stop = tick_price(entry - distance, tick, True)
        if stop is None or not 0 < stop < entry:
            return {}
        risk = entry - stop
        target = (
            max(entry + 2 * risk, 2 * row["PRIOR_HIGH_20"] - row["PRIOR_LOW_20"])
            if strategy_id == native.DONCHIAN
            else entry + 1.5 * risk
        )
        target = tick_price(target, tick, True)
        result.update(
            stoploss=stop,
            risk_per_share=risk,
            target2=target,
            second_target=target,
            reward_risk=(target - entry) / risk,
            risk_reward=f"1:{(target - entry) / risk:.2f}",
        )
    return result
