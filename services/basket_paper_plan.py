"""Versioned paper-only exit rules for the daily EMA/pivot basket."""

from scanner.vwma_yearly import entry_plan, participation, stop_conditions

STRATEGY_ID = "tf_ema20_50_yearly_pivot_basket"
NAME = "EMA 20/50 · Yearly Fibonacci Basket"
VERSION = "ema-yearly-pivot-basket-paper-v1"


def plan_at_fill(source, price):
    levels = source["pivot_levels"]
    row = {f"FIB_YEAR_{name}": value for name, value in levels.items()}
    plan = entry_plan(row, entry=price)
    if (
        not plan
        or source["entry_pivot"] not in levels.values()
        or not 0 < source["entry_pivot"] < price
        or (plan["partial_target"] - price) / plan["risk_per_share"] < 2
    ):
        raise ValueError("The paper fill must leave at least 2R to yearly R1")
    return {
        **plan,
        "strategy_id": STRATEGY_ID,
        "entry_order_type": "MARKET_QUOTE",
        "entry_pivot": source["entry_pivot"],
        "policy_version": VERSION,
        "mode": "swing",
        "side": "LONG",
        "direction": 1,
        "annual": True,
        "trailing": True,
        "initial_stop": plan["stoploss"],
        "initial_stoploss": plan["stoploss"],
        "partial_taken": False,
        "last_candle_at": None,
    }


def closed_exit(previous, candle, plan):
    close = candle["close"]
    checks = stop_conditions(previous, candle, plan["stoploss"])
    if checks["rsi_below_30_and_gap_down"]:
        return "RSI_GAP_CLOSE_CONFIRMED_EXIT"
    if checks["selling_volume_and_close_below_support"]:
        return "SELLING_VOLUME_SUPPORT_EXIT"
    if plan["partial_taken"]:
        confirmed = participation(candle)
        r2 = plan["second_target"]
        if candle["high"] >= r2 and not (close > r2 and confirmed):
            return "R2_CLOSE_CONFIRMED_PROFIT"
        if confirmed:
            cleared = [
                plan["pivot_levels"][name]
                for name in ("R1", "R2")
                if close > plan["pivot_levels"][name]
            ]
            plan["stoploss"] = max([plan["stoploss"], *cleared])
    return None
