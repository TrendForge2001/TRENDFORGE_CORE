"""Daily long-only research proposals from the scanner expansion review."""

from indicators.approved_strategies import attach_references, reference_maps
from indicators.candlestick import CandlestickPatterns
from indicators.ema_pivot import wilder_rsi14
from indicators.momentum import MomentumIndicators
from indicators.volatility import VolatilityIndicators
from scanner.portfolio_policy import number

VERSION = "scanner-expansion-daily-v1"

ADX = "tf_adx_trend_pullback"
MACD = "tf_macd_momentum_turn"
DONCHIAN = "tf_donchian_breakout"
PIVOT = "tf_pivot_reversal"

SETUPS = {
    ADX: (
        "ADX Trend Pullback",
        (
            "EMA_20",
            "EMA_50",
            "ADX",
            "ATR",
            "RSI_WILDER_14",
            "FIB_MONTH_P",
            "FIB_MONTH_R1",
            "FIB_MONTH_R2",
            "FIB_MONTH_R3",
        ),
        "EMA20 above EMA50, ADX ≥ 25, low touches the EMA20 ± 0.5 ATR zone, close recovers EMA20, and RSI 45–65 rises.",
        "Use the nearer valid EMA50 or entry minus 1.5 ATR.",
        "Use the nearer of 2R or the next monthly Fibonacci resistance that offers at least 1.5R.",
    ),
    MACD: (
        "MACD Momentum Turn",
        ("MACD", "MACD_SIGNAL", "VOL_SMA_20_PREV", "PRIOR_LOW_20"),
        "MACD crosses above its signal with volume ≥ 1.1× the prior 20-session average.",
        "Use the previous 20-session low.",
        "Exit at 1.5R.",
    ),
    DONCHIAN: (
        "Donchian Breakout",
        ("PRIOR_HIGH_20", "PRIOR_LOW_20", "ADX", "RSI_WILDER_14"),
        "Close crosses above the previous 20-session high, with ADX ≥ 20 and RSI ≥ 55.",
        "Use the previous 20-session low.",
        "Use the 20-session range projection if it offers at least 2R, otherwise use 2R.",
    ),
    PIVOT: (
        "Pivot Reversal",
        (
            "HAMMER",
            "BULLISH_ENGULFING",
            "RSI_WILDER_14",
            "FIB_MONTH_S1",
            "FIB_MONTH_P",
            "FIB_MONTH_R1",
        ),
        "Bullish engulfing or bullish hammer tests monthly S1 and closes at or above it. RSI rises while below 45.",
        "Use the reversal candle low.",
        "Use the first of monthly P or R1 with at least 1.5R.",
    ),
}


def prepare(daily, strategy_id):
    frame = daily.copy()
    if strategy_id in (ADX, DONCHIAN):
        MomentumIndicators.add_adx(frame)
    if strategy_id != MACD:
        frame["RSI_WILDER_14"] = wilder_rsi14(frame.close)
    if strategy_id == ADX:
        for span in (20, 50):
            frame[f"EMA_{span}"] = frame.close.ewm(
                span=span, adjust=False, min_periods=span
            ).mean()
        VolatilityIndicators.add_atr(frame)
    if strategy_id == MACD:
        MomentumIndicators.add_macd(frame)
        frame["VOL_SMA_20_PREV"] = frame.volume.shift().rolling(20).mean()
    if strategy_id in (DONCHIAN, MACD):
        frame["PRIOR_LOW_20"] = frame.low.shift().rolling(20).min()
    if strategy_id == DONCHIAN:
        frame["PRIOR_HIGH_20"] = frame.high.shift().rolling(20).max()
    if strategy_id == PIVOT:
        CandlestickPatterns.add_hammer(frame)
        CandlestickPatterns.add_bullish_engulfing(frame)
    if strategy_id in (ADX, PIVOT):
        frame = attach_references(frame, reference_maps(daily))
    return frame


def plan(row, strategy_id, entry, tick):
    from scanner.approved_strategies import tick_price

    pivots = {
        key: value
        for key in ("P", "R1", "R2", "R3")
        if (value := number(row.get(f"FIB_MONTH_{key}"))) is not None
    }
    if strategy_id == ADX:
        stop = max(
            (
                value
                for value in (row["EMA_50"], entry - 1.5 * row["ATR"])
                if value < entry
            ),
            default=None,
        )
    elif strategy_id == PIVOT:
        stop = row["low"]
    else:
        stop = row["PRIOR_LOW_20"]
    stop = tick_price(stop, tick, False)
    if stop is None or not 0 < stop < entry:
        return {}
    risk = entry - stop
    if strategy_id == DONCHIAN:
        high = row["PRIOR_HIGH_20"]
        target = max(entry + 2 * risk, high + high - row["PRIOR_LOW_20"])
    elif strategy_id == MACD:
        target = entry + 1.5 * risk
    else:
        choices = ("P", "R1") if strategy_id == PIVOT else ("P", "R1", "R2", "R3")
        targets = [
            pivots[k]
            for k in choices
            if k in pivots and pivots[k] >= entry + 1.5 * risk
        ]
        if strategy_id == PIVOT and not targets:
            return {}
        target = (
            min(targets) if strategy_id == PIVOT else min([entry + 2 * risk, *targets])
        )
    target = tick_price(target, tick, True)
    reward = (target - entry) / risk
    return {
        "entry": entry,
        "stoploss": stop,
        "partial_target": None,
        "target2": target,
        "second_target": target,
        "stop_is_resting_order": True,
        "pivot_levels": pivots,
        "risk_per_share": risk,
        "reward_risk": reward,
        "risk_reward": f"1:{reward:.2f}",
    }


def evaluate(previous, row, strategy_id, tick):
    values = {key: number(row.get(key)) for key in SETUPS[strategy_id][1]}
    if strategy_id == PIVOT:
        for key in ("HAMMER", "BULLISH_ENGULFING"):
            raw = row.get(key)
            values[key] = int(raw) if isinstance(raw, bool) else number(raw)
    close, low, opening, volume = (
        number(row.get(k)) for k in ("close", "low", "open", "volume")
    )
    rsi, prior_rsi = values.get("RSI_WILDER_14"), number(previous.get("RSI_WILDER_14"))
    required = set(values) - (
        {"FIB_MONTH_P", "FIB_MONTH_R1", "FIB_MONTH_R2", "FIB_MONTH_R3"}
        if strategy_id == ADX
        else set()
    )
    ready = all(values[k] is not None for k in required) and None not in (
        close,
        low,
        opening,
        volume,
    )
    checks = {"native_indicator_warmup": ready}
    if ready and strategy_id == ADX:
        fast, atr = values["EMA_20"], values["ATR"]
        checks.update(
            ema_uptrend=fast > values["EMA_50"],
            adx_at_least_25=values["ADX"] >= 25,
            pullback_to_ema20=atr > 0
            and abs(low - fast) <= 0.5 * atr
            and close >= fast,
            rising_rsi_45_to_65=prior_rsi is not None
            and 45 <= rsi <= 65
            and rsi > prior_rsi,
        )
    if ready and strategy_id == MACD:
        prior_macd, prior_signal = (
            number(previous.get(k)) for k in ("MACD", "MACD_SIGNAL")
        )
        average = values["VOL_SMA_20_PREV"]
        checks.update(
            bullish_macd_cross=None not in (prior_macd, prior_signal)
            and prior_macd <= prior_signal
            and values["MACD"] > values["MACD_SIGNAL"],
            volume_at_least_1_1x=average > 0 and volume >= 1.1 * average,
        )
    if ready and strategy_id == DONCHIAN:
        high = values["PRIOR_HIGH_20"]
        prior_close, prior_high = (
            number(previous.get("close")),
            number(previous.get("PRIOR_HIGH_20")),
        )
        checks.update(
            close_breaks_prior_20_high=None not in (prior_close, prior_high)
            and prior_close <= prior_high
            and close > high,
            adx_at_least_20=values["ADX"] >= 20,
            rsi_at_least_55=rsi >= 55,
        )
    if ready and strategy_id == PIVOT:
        checks.update(
            bullish_reversal_candle=bool(
                values["BULLISH_ENGULFING"] or (values["HAMMER"] and close > opening)
            ),
            monthly_s1_reclaim=low <= values["FIB_MONTH_S1"] <= close,
            rising_rsi_below_45=prior_rsi is not None and prior_rsi < rsi < 45,
        )
    risk = (
        plan({**values, "low": low}, strategy_id, close, tick)
        if all(checks.values())
        else {}
    )
    checks["valid_stop_and_target"] = bool(risk)
    signal = "BUY" if risk else "WAIT"
    score = round(100 * sum(checks.values()) / len(checks), 2)
    return {
        "signal": signal,
        "score": score,
        "confidence": score,
        "trigger": signal,
        "risk": risk,
        "entry_plan": risk,
        "evidence": checks,
        "checks": checks,
        "entry_state": "ARMED" if risk else "WAIT",
        "indicators": values,
        "signal_semantics": "Long-only research; completed daily candles",
    }
