"""R72.5.1 canonical technical-strategy registry.

The registry is intentionally declarative.  It records the notebook-derived
TrendForge strategies and clearly labelled template-style strategies without
changing the execution engine yet.  R72.5.2+ consume these definitions for
scanner/backtest/paper execution.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

from scanner.ema_pivot_setups import EMA_PIVOT_SETUPS, setup_indicators
from scanner.expansion_setups import SETUPS as EXPANSION_SETUPS
from scanner.netvol_ema_rsi_pivot import INDICATORS as NETVOL_INDICATORS, STRATEGY_ID as NETVOL_ID, LONG_STRATEGY_ID as NETVOL_LONG_ID, LONG_INDICATORS as NETVOL_LONG_INDICATORS
from scanner.vwma_yearly import INDICATORS as VWMA_YEARLY_INDICATORS
from scanner.vwma_yearly import STRATEGY_ID as VWMA_YEARLY_ID
from scanner.weekly_floor import INDICATORS as WEEKLY_FLOOR_INDICATORS
from scanner.weekly_floor import STRATEGY_ID as WEEKLY_FLOOR_ID

# Indicator corrections invalidate historical promotion evidence as well as
# strategy edits. Existing paper positions retain their exit-only lineage.
REGISTRY_VERSION = "strategy-v21-net-volume-s2-s3-stops"


@dataclass(frozen=True, slots=True)
class StrategyDefinition:
    strategy_id: str
    name: str
    source: str
    family: str
    description: str
    modes: tuple[str, ...]
    intervals: tuple[str, ...]
    default_interval: str
    universes: tuple[str, ...]
    indicators: tuple[str, ...]
    entry_rules: tuple[str, ...]
    exit_rules: tuple[str, ...]
    target_rules: tuple[str, ...]
    stoploss_rules: tuple[str, ...]
    risk_rules: tuple[str, ...]
    paper_eligible: bool = True
    implementation_status: str = "registered"
    notes: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    direction: str = "LONG"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return {
            key: list(value) if isinstance(value, tuple) else value
            for key, value in payload.items()
        }


U = ("NIFTY 100", "NIFTY 200", "NIFTY 500")


def _s(
    strategy_id: str,
    name: str,
    source: str,
    family: str,
    description: str,
    *,
    modes: tuple[str, ...],
    intervals: tuple[str, ...],
    default_interval: str,
    indicators: tuple[str, ...],
    entry: tuple[str, ...],
    exit: tuple[str, ...],
    targets: tuple[str, ...] = (),
    stops: tuple[str, ...] = (),
    risk: tuple[str, ...] = (),
    paper_eligible: bool = True,
    status: str = "registered",
    notes: tuple[str, ...] = (),
    ambiguities: tuple[str, ...] = (),
    direction: str = "LONG",
) -> StrategyDefinition:
    return StrategyDefinition(
        strategy_id=strategy_id,
        name=name,
        source=source,
        family=family,
        description=description,
        modes=modes,
        intervals=intervals,
        default_interval=default_interval,
        universes=U,
        indicators=indicators,
        entry_rules=entry,
        exit_rules=exit,
        target_rules=targets,
        stoploss_rules=stops,
        risk_rules=risk,
        paper_eligible=paper_eligible,
        implementation_status=status,
        notes=notes,
        ambiguities=ambiguities,
        direction=direction,
    )


STRATEGIES: tuple[StrategyDefinition, ...] = (
    _s(
        "tf_intraday_ema9_20_momentum",
        "Intraday EMA 9/20 Momentum",
        "user_notebook",
        "intraday_trend",
        "15-minute momentum crossover with RSI and volume confirmation.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=("EMA_9", "EMA_20", "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            "EMA_9 crosses above EMA_20 after candle close.",
            "RSI_14 >= 60.",
            "Volume > VOL_SMA_20.",
            "Entry only after 09:45 IST.",
        ),
        exit=(
            "EMA_9 crosses below EMA_20.",
            "RSI_14 <= 40 indicates bearish momentum loss.",
            "Normal intraday square-off at 15:00 IST; hard safety cutoff 15:10 IST.",
        ),
        targets=("Minimum reward:risk 1.5:1.",),
        stops=("ATR/pivot support stop; never widen after entry.",),
        risk=(
            "Maximum 25% of paper capital per trade.",
            "Maximum 3 intraday trades.",
        ),
    ),
    _s(
        "tf_intraday_ema20_50_rsi_volume",
        "Intraday EMA 20/50 + RSI + Volume",
        "user_notebook",
        "intraday_trend",
        "Notebook EMA20/50 entry setup with proximity, RSI and volume confirmation.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=("EMA_20", "EMA_50", "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            "EMA_20 bullish crossover above EMA_50.",
            "Price must be within 1% of the crossover/reference EMA area.",
            "RSI_14 > 60.",
            "Volume > VOL_SMA_20.",
            "Entry only after 09:45 IST.",
        ),
        exit=(
            "EMA_20 bearish crossover below EMA_50 or confirmed trend reversal.",
            "RSI deterioration confirms exit.",
            "Intraday square-off by 15:00 IST; hard cutoff 15:10 IST.",
        ),
        targets=("Basic intraday reward:risk minimum 1.5:1.",),
        stops=("Use nearest technical support / pivot or ATR protective stop.",),
        risk=("Maximum 25% capital per trade.", "Maximum 3 intraday trades."),
    ),
    _s(
        "tf_intraday_vwma9_26_rsi_volume",
        "Intraday VWMA 9/26 + RSI + Volume",
        "user_notebook",
        "intraday_trend",
        "NIFTY scanner rule using VWMA 9/26 crossover, RSI and Volume MA20.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=("VWMA_9", "VWMA_26", "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            "VWMA_9 crosses above VWMA_26.",
            "Price is within 1% of the VWMA crossover/reference.",
            "RSI_14 > 60.",
            "Volume > VOL_SMA_20.",
        ),
        exit=(
            "VWMA_9 crosses below VWMA_26.",
            "RSI_14 < 40 is bearish confirmation.",
        ),
        targets=("Minimum reward:risk 1.5:1.",),
        stops=("Technical support / ATR stop.",),
        risk=("Paper-only until validated.",),
    ),
    _s(
        "tf_intraday_supertrend_vwap_pivots",
        "Intraday Supertrend + VWAP + Fibonacci Pivots",
        "user_notebook",
        "intraday_trend",
        "15-minute Supertrend/VWAP strategy with RSI, volume and Fibonacci pivots.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=(
            "SUPERTREND_10_3", "SUPERTREND_DIR", "RSI_14",
            "VOL_SMA_20", "VWAP", "FIB_PIVOT", "FIB_R1", "FIB_S1",
        ),
        entry=(
            "Trade only after candle close.",
            "Supertrend direction and RSI must confirm the trade direction.",
            "Volume > VOL_SMA_20.",
            "VWAP and Fibonacci pivot location act as support/resistance filters.",
        ),
        exit=(
            "Close on Supertrend direction reversal.",
            "RSI < 30 is an emergency weakness condition in the notebook.",
        ),
        targets=("Prefer nearest Fibonacci R1/R2/R3 or minimum 1.5R.",),
        stops=("Prefer nearest Fibonacci S1/support or Supertrend/ATR stop.",),
        risk=("Maximum 25% capital per trade.",),
        ambiguities=(
            "Notebook VWAP wording says buy below 1% / sell above 1%; exact distance semantics remain for R72.5.2 execution review.",
            "Notebook pivot '50% between levels' gate is preserved as a future scanner filter, not silently reinterpreted here.",
        ),
    ),
    _s(
        "tf_swing_ema20_50_rsi_volume",
        "Swing EMA 20/50 + RSI + Volume",
        "user_notebook",
        "swing_trend",
        "Daily EMA20/50 crossover strategy with RSI and Volume MA20 confirmation.",
        modes=("swing",),
        intervals=("1d",),
        default_interval="1d",
        indicators=("EMA_20", "EMA_50", "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            "EMA_20 crosses above EMA_50.",
            "Price is within 1% of the crossover/reference EMA.",
            "RSI_14 > 60.",
            "Volume > VOL_SMA_20.",
        ),
        exit=(
            "EMA_20 crosses below EMA_50 or bearish candle reversal is confirmed.",
            "Exit when volume remains below VOL_SMA_20 for the notebook-defined persistence window.",
        ),
        targets=(
            "Scale out 50% at Target 1.",
            "Scale out 25% at Target 2.",
            "Scale out final 25% at Target 3.",
        ),
        stops=("ATR/pivot support stop.",),
        risk=("Maximum 50% cash allocation per swing trade.", "Maximum 2 concurrent swing setups."),
    ),
    _s(
        "tf_swing_vwma9_26_rsi_volume",
        "Swing VWMA 9/26 + RSI + Volume",
        "user_notebook",
        "swing_trend",
        "Daily VWMA 9/26 crossover with RSI and Volume MA20.",
        modes=("swing",),
        intervals=("1d",),
        default_interval="1d",
        indicators=("VWMA_9", "VWMA_26", "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            "VWMA_9 crosses above VWMA_26.",
            "RSI_14 > 60.",
            "Volume > VOL_SMA_20.",
        ),
        exit=("VWMA_9 crosses below VWMA_26 or momentum/volume confirmation is lost.",),
        targets=("Use staged swing targets after risk calibration.",),
        stops=("ATR or nearest support stop.",),
        risk=("Paper-only until multi-strategy validation is complete.",),
    ),
    _s(
        "tf_swing_macd_trend",
        "Swing / Positional MACD Trend",
        "user_notebook",
        "swing_momentum",
        "Daily/weekly directional trend strategy using MACD with higher-period EMA context.",
        modes=("swing", "positional"),
        intervals=("1d", "1wk"),
        default_interval="1d",
        indicators=("EMA_50", "EMA_100", "EMA_200", "RSI_20", "MACD", "MACD_SIGNAL"),
        entry=("MACD bullish crossover with higher-timeframe EMA trend confirmation.",),
        exit=("Exit on MACD bearish crossover.",),
        targets=("Trend-following target; allow staged profit booking.",),
        stops=("ATR / structural support stop.",),
        risk=("Maximum 50% cash allocation per swing/positional trade.",),
    ),
    _s(
        "tf_medium_ema50_100",
        "Medium-Term EMA 50/100",
        "user_notebook",
        "positional_trend",
        "Medium-term EMA 50/100 crossover regime.",
        status="review_required",
        paper_eligible=False,
        notes=("Source momentum confirmation, staged targets and stop rules require explicit review before simulation or execution.",),
        modes=("positional",),
        intervals=("1d", "1wk"),
        default_interval="1d",
        indicators=("EMA_50", "EMA_100", "RSI_20", "MACD"),
        entry=("EMA_50 crosses above EMA_100 with momentum confirmation.",),
        exit=("EMA_50 crosses below EMA_100 or MACD bearish crossover.",),
        targets=("Trend-following staged targets.",),
        stops=("Structural/ATR stop.",),
    ),
    _s(
        "tf_long_ema100_200",
        "Long-Term EMA 100/200",
        "user_notebook",
        "positional_trend",
        "Long-term EMA 100/200 trend regime.",
        status="review_required",
        paper_eligible=False,
        notes=("Source momentum confirmation, staged targets and stop rules require explicit review before simulation or execution.",),
        modes=("positional",),
        intervals=("1d", "1wk"),
        default_interval="1d",
        indicators=("EMA_100", "EMA_200", "RSI_20", "MACD"),
        entry=("EMA_100 crosses above EMA_200 with trend confirmation.",),
        exit=("EMA_100 crosses below EMA_200 or MACD bearish crossover.",),
        targets=("Long-term trend targets.",),
        stops=("Long-term structural stop.",),
    ),
    _s(
        "tf_golden_cross_50_200",
        "Golden Cross EMA 50/200",
        "user_notebook",
        "positional_trend",
        "Classic EMA50/200 golden-cross trend setup.",
        modes=("positional",),
        intervals=("1d", "1wk"),
        default_interval="1d",
        indicators=("EMA_50", "EMA_200", "RSI_20", "VOL_SMA_50"),
        entry=("EMA_50 crosses above EMA_200.",),
        exit=("EMA_50 crosses below EMA_200 (death cross) or trend invalidation.",),
        targets=("Trend-following targets.",),
        stops=("Structural support stop.",),
    ),
    _s(
        "tf_rsi_momentum_confirmation",
        "RSI Momentum Confirmation",
        "user_notebook",
        "momentum",
        "Momentum regime separated from mean-reversion RSI rules.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="1d",
        indicators=("RSI_14", "EMA_20", "EMA_50", "VOL_SMA_20"),
        entry=(
            "RSI_14 >= 60 is bullish only when EMA and volume conditions confirm.",
            "RSI between 40 and 60 is neutral: no signal.",
        ),
        exit=("RSI_14 <= 40 is bearish when EMA and volume confirm.",),
        targets=("Use parent strategy target rules.",),
        stops=("Use parent strategy stop rules.",),
        paper_eligible=False,
        notes=("Confirmation strategy; designed to be combined with a directional setup.",),
    ),
    _s(
        "tf_rsi_mean_reversion",
        "RSI Mean Reversion",
        "user_notebook",
        "mean_reversion",
        "Oversold/overbought RSI setup kept separate from momentum RSI logic.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="1d",
        indicators=("RSI_14", "EMA_20", "EMA_50", "VOL_SMA_20"),
        entry=("RSI_14 < 30 identifies oversold state; require EMA/volume confirmation before any buy.",),
        exit=("RSI_14 > 70 identifies overbought state; require EMA/volume confirmation before any sell/exit.",),
        targets=("Mean-reversion target toward trend reference.",),
        stops=("Structural/ATR stop.",),
        paper_eligible=False,
    ),
    _s(
        "tpl_supertrend_rsi",
        "Template · Supertrend + RSI",
        "template",
        "trend",
        "Generic trend template using Supertrend direction and RSI confirmation.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="15m",
        indicators=("SUPERTREND_10_3", "SUPERTREND_DIR", "RSI_14", "ATR"),
        entry=("Supertrend bullish and RSI_14 > 55.",),
        exit=("Supertrend bearish or RSI momentum loss.",),
        targets=("2R reference target.",),
        stops=("Supertrend or ATR stop.",),
    ),
    _s(
        "tpl_ema_adx_trend",
        "Template · EMA + ADX Trend",
        "template",
        "trend",
        "Generic EMA trend template confirmed by ADX and directional movement.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="1d",
        indicators=("EMA_20", "EMA_50", "ADX", "+DI", "-DI", "ATR"),
        entry=("EMA_20 > EMA_50, ADX >= 20 and +DI > -DI.",),
        exit=("EMA trend reverses or -DI overtakes +DI.",),
        targets=("2R reference target.",),
        stops=("ATR stop.",),
    ),
    _s(
        "tpl_vwap_volume_breakout",
        "Template · VWAP + Volume Breakout",
        "template",
        "breakout",
        "Generic intraday breakout above VWAP with relative-volume confirmation.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=("VWAP", "BREAKOUT", "RVOL", "VOL_SMA_20", "ATR"),
        entry=("Close above VWAP on fresh breakout with RVOL > 1.2.",),
        exit=("Close below VWAP or breakout failure.",),
        targets=("2R reference target.",),
        stops=("VWAP/ATR protective stop.",),
    ),
    _s(
        "tpl_macd_trend_confirmation",
        "Template · MACD Trend Confirmation",
        "template",
        "momentum",
        "Generic MACD crossover aligned with EMA trend.",
        modes=("swing", "positional"),
        intervals=("1d",),
        default_interval="1d",
        indicators=("MACD", "MACD_SIGNAL", "MACD_HIST", "EMA_20", "EMA_50"),
        entry=("MACD bullish crossover while EMA_20 > EMA_50.",),
        exit=("MACD bearish crossover.",),
        targets=("Trend-following target.",),
        stops=("ATR/EMA invalidation stop.",),
    ),
    _s(
        "tpl_bollinger_breakout",
        "Template · Bollinger Breakout",
        "template",
        "breakout",
        "Generic volatility breakout using Bollinger upper band and volume.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="1d",
        indicators=("BB_UPPER", "BB_MID", "BB_LOWER", "RVOL", "ATR"),
        entry=("Close above BB_UPPER with elevated relative volume.",),
        exit=("Close below BB_MID or momentum failure.",),
        targets=("ATR expansion target.",),
        stops=("BB_MID/ATR stop.",),
    ),
    _s(
        "tpl_volume_breakout",
        "Template · Volume Breakout",
        "template",
        "breakout",
        "Generic price breakout confirmed by volume above moving average.",
        modes=("intraday", "swing"),
        intervals=("15m", "1d"),
        default_interval="1d",
        indicators=("BREAKOUT", "VOL_SMA_20", "RVOL", "ATR"),
        entry=("Fresh price breakout with Volume > VOL_SMA_20 and RVOL > 1.2.",),
        exit=("Breakout failure or close below support.",),
        targets=("2R reference target.",),
        stops=("Breakout support/ATR stop.",),
    ),
    _s(
        "tpl_52week_high_momentum",
        "Template · 52-Week High Momentum",
        "template",
        "momentum",
        "Generic daily momentum setup near the rolling 52-week high.",
        modes=("swing", "positional"),
        intervals=("1d",),
        default_interval="1d",
        indicators=("HIGH_252", "DIST_52W_HIGH_PCT", "RSI_14", "VOL_SMA_20"),
        entry=("Close is within 5% of HIGH_252 with RSI_14 >= 60 and Volume > VOL_SMA_20.",),
        exit=("Momentum loss or break below trend support.",),
        targets=("Trend-following target.",),
        stops=("ATR / structural support stop.",),
    ),
)

SHORT_STRATEGIES = tuple(
    _s(
        strategy_id,
        name,
        "user_analysis",
        "intraday_short",
        "Bearish counterpart of the owner's existing crossover setup; unleveraged paper simulation only.",
        modes=("intraday",),
        intervals=("15m",),
        default_interval="15m",
        indicators=(fast, slow, "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(
            f"{fast} crosses below {slow} on a completed 15-minute candle.",
            "RSI_14 <= 40 and volume > VOL_SMA_20.",
            "Entry signal at or after 09:45 IST; fresh same-session quote required.",
            *( (f"Close within 1% of {fast}.",) if fast == "VWMA_9" else () ),
        ),
        exit=(
            f"{fast} crosses above {slow} or RSI_14 >= 60.",
            "Buy to cover at the protective stop/target or 15:00 IST square-off.",
        ),
        targets=("Target = entry minus 2 × initial risk/share (risk:reward 1:2).",),
        stops=("Stop = entry plus 1.5 × ATR; never widen after entry.",),
        risk=("Intraday only; no leverage or overnight short entries.",
              "Same shared paper risk, storage, validation and kill controls as long entries."),
        notes=("New bearish counterpart requested by the owner; not a notebook transcription or a Streak preset.",),
        direction="SHORT",
    )
    for strategy_id, name, fast, slow in (
        ("tf_intraday_ema9_20_short", "Intraday SHORT · EMA 9/20 + RSI + Volume", "EMA_9", "EMA_20"),
        ("tf_intraday_vwma9_26_short", "Intraday SHORT · VWMA 9/26 + RSI + Volume", "VWMA_9", "VWMA_26"),
    )
)
ADDITIONAL_SHORT_STRATEGIES = tuple(
    _s(
        strategy_id, name, "user_analysis", "intraday_short",
        description,
        modes=("intraday",), intervals=("15m",), default_interval="15m",
        indicators=(*indicators, "RSI_14", "VOL_SMA_20", "ATR"),
        entry=(*entry,
               "RSI_14 <= 45 and volume > VOL_SMA_20.",
               "Completed same-session 15-minute candles; signal starts at/after 09:45 and before 14:45 IST."),
        exit=(*exit,
              "Buy to cover at the stop/target or 15:00 IST square-off."),
        targets=("Target = entry minus 2 × initial risk/share (risk:reward 1:2).",),
        stops=("Stop = entry plus 1.5 × ATR; never widen after entry.",),
        risk=("Intraday only; full-notional collateral, no leverage or overnight shorts.",
              "Existing validation, capital reserve, position limits, fresh quotes and kill gates apply."),
        notes=("Owner-requested research rules; not a copied Streak preset. No profitability or market-regime claim.",),
        direction="SHORT",
    )
    for strategy_id, name, description, indicators, entry, exit in (
        (
            "tf_intraday_vwap_breakdown_short",
            "Intraday SHORT · Session VWAP Breakdown",
            "A fresh close below the NSE-session VWAP with bearish EMA context.",
            ("VWAP_SESSION", "EMA_9", "EMA_20"),
            ("Previous close >= previous session VWAP; current close < current session VWAP.",
             "EMA_9 < EMA_20; both candles belong to the same NSE session."),
            ("Close recovers above session VWAP or RSI_14 >= 60.",),
        ),
        (
            "tf_intraday_low20_breakdown_short",
            "Intraday SHORT · 20-Candle Low Breakdown",
            "A fresh close below the prior 20-candle low, excluding the signal candle.",
            ("LOW_20_PREV", "EMA_20"),
            ("Close < LOW_20_PREV and previous close >= previous LOW_20_PREV.",
             "Close < EMA_20; the rolling reference may include earlier sessions."),
            ("Close recovers above EMA_20 or RSI_14 >= 60.",),
        ),
        (
            "tf_intraday_ema_adx_continuation_short",
            "Intraday SHORT · EMA / ADX Bearish Continuation",
            "Continuation in an established bearish EMA/ADX trend, without requiring a new EMA crossover.",
            ("EMA_20", "EMA_50", "ADX", "+DI", "-DI"),
            ("EMA_20 < EMA_50, ADX >= 20 and -DI > +DI.",
             "Current close breaks below the previous completed candle low."),
            ("Close recovers above EMA_20, +DI > -DI, or RSI_14 >= 60.",),
        ),
    )
)
STRATEGIES = (*STRATEGIES, *SHORT_STRATEGIES, *ADDITIONAL_SHORT_STRATEGIES)

EMA_PIVOT_STRATEGIES = tuple(
    _s(
        key, setup.name, "user_analysis", "ema_pivot_research",
        "Owner-supplied, unvalidated research setup. A signal arms a next-candle breakout trigger; it is not a fill.",
        modes=("intraday", "swing", "positional") if setup.slow == 200 else ("intraday", "swing"),
        intervals=("15m", "1d"), default_interval="1d",
        indicators=setup_indicators(setup),
        entry=(
            (f"EMA {setup.fast} crosses {'above' if setup.direction == 1 else 'below'} EMA {setup.slow} on the latest completed candle; close beyond both."
             if setup.fast != 50 else
             f"EMA 50 {'above' if setup.direction == 1 else 'below'} EMA 100; candle range touches EMA 50 and closes on the trend side."),
            (f"RSI(14) crosses {'above' if setup.direction == 1 else 'below'} 50."
             if setup.fast == 50 else f"RSI(14) within {setup.rsi_min:g}–{setup.rsi_max:g}, inclusive."),
            f"MACD(12,26,9) {'above' if setup.direction == 1 else 'below'} signal; " +
            ("histogram positive and rising." if setup.direction == 1 else "histogram negative and falling.")
            if setup.fast == 9 else
            (f"MACD {'above' if setup.direction == 1 else 'below'} signal; histogram {'rising' if setup.direction == 1 else 'falling'}."
             if setup.fast == 50 else f"MACD {'above' if setup.direction == 1 else 'below'} signal and {'above' if setup.direction == 1 else 'below'} zero."),
            f"Close {'above' if setup.direction == 1 else 'below'} traditional P. Intraday: previous day; daily: previous " + ("month." if setup.slow == 200 else "week."),
            "Optional volume > 1.5 × mean of the preceding 20 candles (signal candle excluded).",
            f"Arm strictly {'above the high' if setup.direction == 1 else 'below the low'} for the next candle only; require at least 1.5R to the next directional pivot and recheck after gap/slippage.",
        ),
        exit=(
            f"Completed close {'below' if setup.direction == 1 else 'above'} EMA {setup.fast}." +
            (" Or an opposing MACD/signal cross." if setup.fast == 9 else
             (" Or RSI < 45 for longs / RSI > 55 for shorts." if setup.fast == 20 else "")),
            "Indicator exits fill next open; protective stops are active intrabar. Intraday square-off at 15:00 IST.",
        ),
        targets=(f"Take half at +{setup.partial_r:g}R; " +
                 (f"move remaining stop to entry, target +{setup.final_r:g}R." if setup.final_r else
                  "trail remainder from highest/lowest close since entry by 3 × current ATR; tighten only, after completed candles."),),
        stops=(f"Initial stop = actual entry {'minus' if setup.direction == 1 else 'plus'} {setup.stop_atr:g} × signal ATR(14).",),
        risk=("Risk cap 0.5% of marked account equity per trade; shared ₹80,000 deployment / ₹20,000 reserve / three-stock limit.",
              "One exposure per stock; short backtests require an explicit available-borrow assumption."),
        paper_eligible=True, status="staged_paper_execution",
        notes=("Not empirically backtested or profitability approved; synthetic execution tests are not performance evidence.",
               "Paper triggers, partial exits and tighten-only trailing stops require durable storage, validation and fresh quotes. Broker orders remain disabled.",
               "RSI and ATR use Wilder smoothing; optional volume uses preceding bars, not same-time-of-day normalization.",
               "First observed reference period is discarded as potentially partial; missing pivots/warm-up block a setup."),
        direction="LONG" if setup.direction == 1 else "SHORT",
    )
    for key, setup in EMA_PIVOT_SETUPS.items()
)
WEEKLY_FLOOR_STRATEGY = _s(
    WEEKLY_FLOOR_ID, "Weekly EMA 50/100 · Gap Recovery · Yearly Floor R2",
    "user_analysis", "weekly_floor_recovery",
    "Owner chart-derived completed-week recovery with Volume EMA30 and annual Floor pivots.",
    modes=("positional",), intervals=("1wk",), default_interval="1wk",
    indicators=WEEKLY_FLOOR_INDICATORS,
    entry=(
        "Weekly EMA50 > EMA100 and close > EMA50.",
        "Open < previous weekly close; bullish close > previous (open + close) / 2.",
        "Weekly volume > its EMA30, including the completed signal week.",
        "Wilder RSI14 > 50 and MACD(12,26,9) > signal; MACD may be below zero.",
        "Confirm at Monday-Sunday calendar-week end IST; enter next observed daily open and recheck fixed stop/R2 after gap/slippage.",
    ),
    exit=("Existing long exits at the signal-week protective stop or entry-year R2; SELL never opens a short.",),
    targets=("Freeze prior-calendar-year Floor R2 at entry; R1 is reference only, no partial booking in v1.",),
    stops=("One assumed instrument tick below the signal-week low; never widen.",),
    risk=("Shared historical account: INR 100000, zero reserve, up to three positions; costs and slippage applied.",),
    paper_eligible=False, status="dedicated_research",
    notes=(
        "Long Term scanner and daily-execution historical backtester; no paper or broker orders.",
        "100 completed-week warm-up; initial observed week/year discarded. Fetch five years of daily history for the selected 2y/5y window.",
        "Twenty pivots back means display history, not a 20-year average or required data window.",
        "OHLC exit sequence unknown: stop takes priority. Synthetic tests do not establish profitability or chart-seed parity.",
    ),
)
VWMA_YEARLY_STRATEGY = _s(
    VWMA_YEARLY_ID, "Daily VWMA 20/50 · Yearly Fibonacci Retest · Conditional Exits",
    "user_analysis", "vwma_yearly_fibonacci",
    "Daily VWMA crossover at prior-year Fibonacci support; bearish setups exit existing longs only.",
    modes=("swing",), intervals=("1d",), default_interval="1d",
    indicators=VWMA_YEARLY_INDICATORS,
    entry=(
        "Completed daily candle tests yearly P/S1/S2/S3 and closes above that support; VWMA20 crosses above VWMA50 on this same candle.",
        "Wilder RSI14 above 50 through 70, with 50–65 preferred; volume strictly above its current-session SMA20.",
        "Enter at the next observed session open plus slippage; recompute the second yearly pivot below the actual fill for sizing.",
        "Skip entries without two distinct positive support levels below the fill or with an opening fill already at/above R1.",
    ),
    exit=(
        "A yearly P/R1/R2/R3 rejection with VWMA20 crossing below VWMA50, RSI crossing below 50 and volume above SMA20 exits existing longs at the next open; never open a short.",
    ),
    targets=(
        "Book floor(initial_quantity/2) at yearly R1; the remainder has a final R3 limit.",
        "At R2, hold for R3 only after a close above R2 with volume above SMA20; otherwise exit the remainder at the next open after R2 was reached.",
        "After R1 partial profit, confirmed high-volume closes above R1/R2 raise the conditional support reference to that pivot for subsequent sessions; never lower it.",
    ),
    stops=(
        "Exit on either complete group: RSI below 30 with an opening below the previous close, OR a red candle with volume above SMA20 and a close below the conditional support reference.",
        "The initial reference is the second distinct yearly pivot strictly below actual entry; a support breach alone is not an exit.",
        "Opening gap exits use the prior completed RSI; exits confirmed at today's close fill at the next observed session open.",
    ),
    risk=("Shared historical INR100000, zero reserve, three stocks maximum; size using 0.5% equity and the conditional support reference including fees. This is planned reference risk, not a guaranteed loss limit; at least two integer shares support the half exit.",),
    paper_eligible=False, status="dedicated_research",
    notes=(
        "Long-only, completed daily candles. Yearly pivots are frozen from the signal year for each position; twenty pivots back is display history.",
        "Selling-volume confirmation uses a red candle and total volume above SMA20; daily OHLCV does not identify individual aggressor-side trades.",
        "Previous observed year needs at least 200 sessions and January/December boundary coverage; first observed year is discarded. No independent exchange-calendar completeness audit.",
        "Fetch five years for annual references and warm-up; selected period limits execution. Same-bar ambiguity favors stops. No empirical profitability claim.",
    ),
)
NETVOL_STRATEGY = _s(
    NETVOL_ID, "Short Term NET VOLUME",
    "user_analysis", "netvol_ema_rsi_pivot",
    "Long-only daily swing and weekly positional signals.",
    modes=("swing", "positional"), intervals=("1d", "1wk"), default_interval="1d",
    indicators=NETVOL_INDICATORS,
    entry=("EMA20 above EMA50 with close above EMA20. Maximum extension is 8% daily and 12% weekly.",
           "RSI14 between 50 and 70, rising or above SMA5. Bullish signed volume above 1.2x prior SMA20 and positive five-bar sum.",
           "Reclaim or bounce at monthly S1, P, or R1 with at least 1.5R to the first higher resistance."),
    exit=("Exit longs on a close below EMA20 with negative signed volume exceeding 1.2x prior SMA20.",),
    targets=("Take half at the first higher monthly resistance and close the balance at the next. With only R3 above entry, use it for the whole position.",),
    stops=("Use a protective stop one tick below monthly S2 when valid; otherwise monthly S3. No EMA, P, S1 or R1 fallback. Recompute at least 1.5R to the first target before entry.",),
    risk=("Use at least 3.5% distance for risk sizing.",), paper_eligible=False,
    status="dedicated_research", notes=("Scanner supports completed daily and weekly candles.",),
)
NETVOL_LONG_STRATEGY = replace(
    NETVOL_STRATEGY, strategy_id=NETVOL_LONG_ID, name="Long Term NET VOLUME",
    indicators=NETVOL_LONG_INDICATORS,
    entry_rules=tuple(rule.replace("EMA20", "EMA50").replace("EMA50 with", "EMA100 with").replace("monthly", "yearly") for rule in NETVOL_STRATEGY.entry_rules),
    exit_rules=tuple(rule.replace("EMA20", "EMA50") for rule in NETVOL_STRATEGY.exit_rules),
    target_rules=tuple(rule.replace("monthly", "yearly") for rule in NETVOL_STRATEGY.target_rules),
    stoploss_rules=tuple(rule.replace("monthly", "yearly") for rule in NETVOL_STRATEGY.stoploss_rules),
)

STRATEGIES = (*STRATEGIES, *EMA_PIVOT_STRATEGIES, WEEKLY_FLOOR_STRATEGY, VWMA_YEARLY_STRATEGY, NETVOL_STRATEGY, NETVOL_LONG_STRATEGY)

# Definitions for retired rules remain private for exit-only handling of existing
# positions. They are never returned by the active catalog or admitted for entry.
_HISTORICAL_BY_ID = {item.strategy_id: item for item in STRATEGIES}
ACTIVE_STRATEGY_IDS = frozenset({
    "tf_intraday_ema9_20_momentum", "tf_intraday_vwma9_26_rsi_volume",
    "tf_swing_ema20_50_rsi_volume", "tf_swing_vwma9_26_rsi_volume",
    "tf_medium_ema50_100", "tf_long_ema100_200",
    "tf_intraday_ema9_20_short", "tf_intraday_vwma9_26_short",
    "tf_intraday_vwap_breakdown_short", "tf_intraday_low20_breakdown_short",
    "tf_intraday_ema_adx_continuation_short",
}) | frozenset(EMA_PIVOT_SETUPS) | {WEEKLY_FLOOR_ID, VWMA_YEARLY_ID, NETVOL_ID, NETVOL_LONG_ID}
STRATEGIES = tuple(item for item in STRATEGIES if item.strategy_id in ACTIVE_STRATEGY_IDS)
# Preserve historical definitions above for positions opened under earlier rules.
from scanner.annual_exit_policy import AFFECTED, EXIT_INDICATORS, EXIT_ONLY, REVIEW_ONLY


def _with_annual_exits(item):
    if item.strategy_id not in AFFECTED:
        return item
    exit_only = item.strategy_id in EXIT_ONLY
    entries = tuple(
        rule.split("; require at least 1.5R")[0] + "."
        if "; require at least 1.5R" in rule
        else rule
        for rule in item.entry_rules
    )
    return replace(
        item,
        name=item.name.replace("Short", "Exit existing long").replace(
            "Bearish", "Bearish Exit"
        )
        if exit_only
        else item.name,
        description=(
            "Bearish setup exits existing longs only; no short entry. "
            if exit_only
            else "Native entry indicators; "
        )
        + "shared yearly Fibonacci conditional exits and staged profit booking.",
        ambiguities=(
            *item.ambiguities,
            "Momentum entry thresholds remain undefined; owner requested entry review only.",
        )
        if item.strategy_id in REVIEW_ONLY
        else (),
        direction="LONG",
        paper_eligible=False,
        implementation_status="review_required"
        if item.strategy_id in REVIEW_ONLY
        else "exit_only"
        if exit_only
        else "conditional_exit_research",
        indicators=tuple(
            dict.fromkeys(
                (
                    *[k for k in item.indicators if k not in {"ATR", "ATR_WILDER_14"}],
                    *EXIT_INDICATORS,
                )
            )
        ),
        entry_rules=(
            "No new entries. The original bearish setup is an exit of an existing long.",
        )
        if exit_only
        else entries,
        exit_rules=(
            "A completed bearish setup exits an existing long at the next observed candle open; never open a short.",
            "Intraday exits use completed 15-minute RSI/volume; square off at 15:00 IST, never hold overnight.",
        ),
        target_rules=tuple(
            rule.replace("sessions", "candles")
            for rule in VWMA_YEARLY_STRATEGY.target_rules
        ),
        stoploss_rules=tuple(
            rule.replace("session", "candle").replace("today", "the current candle")
            for rule in VWMA_YEARLY_STRATEGY.stoploss_rules
        ),
        risk_rules=VWMA_YEARLY_STRATEGY.risk_rules,
        notes=(
            "Entry indicators retained; ATR brackets and traditional-pivot 1.5R headroom are replaced by yearly Fibonacci reference sizing.",
            "Yearly levels frozen from the signal year. Daily history is required even for intraday annual references.",
            "Group A compares the native candle open with the previous native candle close; intraday means 15-minute candles.",
            "Research only. Revised rules invalidate prior validation; automated entries remain unapproved.",
        ),
    )

STRATEGIES = tuple(_with_annual_exits(item) for item in STRATEGIES)
_V10_STRATEGIES = STRATEGIES
from scanner.approved_strategies import definition as approved_definition

STRATEGIES = tuple(approved_definition(item) for item in STRATEGIES)
_PRE_GEMINI_STRATEGIES = STRATEGIES
from scanner.gemini_policy import (
    PIVOT as GEMINI_PIVOT,
    SWING as GEMINI_SWING,
    POSITIONAL as GEMINI_POSITIONAL,
)


def _gemini_definition(item):
    key = item.strategy_id
    if key not in GEMINI_SWING | GEMINI_POSITIONAL | {GEMINI_PIVOT}:
        return item
    return replace(
        item,
        paper_eligible=key != GEMINI_PIVOT,
        implementation_status="gemini_research_only"
        if key == GEMINI_PIVOT
        else item.implementation_status,
        risk_rules=(
            "At most three positions; each capped at 33% of equity. Positional pair defaults to 2% planned risk; swing sizing uses max(structural distance, 3.5% of entry), rejecting structural stops below 2%. Fees and slippage remain additional risk.",
        ),
        target_rules=item.target_rules
        if key in GEMINI_POSITIONAL
        else (
            "RSI-volume swing: book half at 1.5 effective R and move remaining stop to breakeven. Pivot research: require 1.5 effective R and at least 4% upside.",
        ),
        stoploss_rules=item.stoploss_rules
        if key in GEMINI_POSITIONAL
        else (
            "Hard protective stop monitored intrabar; opening gaps fill at the observed price, so loss can exceed planned R.",
        ),
        exit_rules=(
            "Keep annual partial-profit and support exits; disable premature BEARISH_SETUP_EXIT.",
        )
        if key in GEMINI_POSITIONAL
        else item.exit_rules,
        entry_rules=(
            *item.entry_rules,
            "NIFTY 50 completed daily close must exceed its daily EMA50; missing index evidence blocks entry.",
        )
        if key in GEMINI_SWING
        else item.entry_rules,
        notes=(
            *item.notes,
            "Gemini revision invalidates earlier validation. Pivot model is quarantined from paper; fresh research is required.",
        ),
    )


STRATEGIES = tuple(_gemini_definition(item) for item in STRATEGIES)

_PRE_SCOPE_STRATEGIES = STRATEGIES
_SUSPENDED_BY_ID = {
    item.strategy_id: replace(
        item, paper_eligible=False,
        implementation_status=(
            "suspended_horizon" if item.modes == ("intraday",)
            else "suspended_bearish"
        ),
        notes=(*item.notes, "Temporarily paused for new scans/entries; existing positions retain their original exits."),
    ) for item in STRATEGIES
    if item.modes == ("intraday",) or item.direction == "SHORT"
}
STRATEGIES = tuple(item for item in STRATEGIES if item.strategy_id not in _SUSPENDED_BY_ID)
# The owner selected Net Volume as the sole active strategy. Keep former
# definitions privately available for restoring and closing existing positions.
_RETIRED_BY_ID = {
    item.strategy_id: replace(item, paper_eligible=False,
                             implementation_status="suspended_strategy")
    for item in STRATEGIES if item.strategy_id not in {NETVOL_ID, NETVOL_LONG_ID}
}
STRATEGIES = tuple(
    replace(item, paper_eligible=True, implementation_status="dedicated_paper",
            notes=(*item.notes, "Daily NIFTY 500 paper execution uses the Net Volume basket. Weekly signals remain research only."))
    for item in STRATEGIES if item.strategy_id in {NETVOL_ID, NETVOL_LONG_ID}
)
STRATEGIES += tuple(
    _s(
        key, name, "user_analysis", "scanner_expansion", entry,
        modes=("swing",), intervals=("1d",), default_interval="1d",
        indicators=indicators, entry=(entry,), exit=("Protective stop or full target.",),
        targets=(target,), stops=(stop,),
        risk=("Historical shared-account sizing at 0.5% equity risk per trade.",),
        paper_eligible=False, status="dedicated_research",
        notes=("Research proposal v1. Backtest and review before paper admission.",),
    )
    for key, (name, indicators, entry, stop, target) in EXPANSION_SETUPS.items()
)
from scanner import positional_paper as positional_scope

_FROZEN_BY_ID = {}
if positional_scope.enabled():
    from scanner import positional_core

    REGISTRY_VERSION = ("strategy-v25-positional-flagships" if positional_core.finalized() else "strategy-v24-positional-core" if positional_core.enabled() else "strategy-v23-positional-risk" if positional_scope.risk_enabled()
                        else "strategy-v22-selected-positional-paper")
    _FROZEN_BY_ID = {
        item.strategy_id: replace(item, paper_eligible=False,
                                 implementation_status="frozen_research")
        for item in STRATEGIES if item.strategy_id in positional_scope.FROZEN
    }
    selected = {item.strategy_id: item for item in (*_PRE_SCOPE_STRATEGIES, *STRATEGIES)}
    STRATEGIES = tuple(
        replace(selected[key], paper_eligible=key in positional_scope.IDS,
                modes=("positional",) if positional_core.weekly_yearly(key) else selected[key].modes,
                intervals=("1wk",) if positional_core.weekly_yearly(key) else selected[key].intervals,
                indicators=tuple(name.replace("FIB_MONTH_", "FIB_YEAR_") for name in selected[key].indicators) if positional_core.weekly_yearly(key) else selected[key].indicators,
                entry_rules=tuple(rule.replace("monthly", "yearly").replace("daily", "completed weekly") for rule in selected[key].entry_rules) if positional_core.weekly_yearly(key) else selected[key].entry_rules,
                target_rules=tuple(rule.replace("monthly", "yearly") for rule in selected[key].target_rules) if positional_core.weekly_yearly(key) else selected[key].target_rules,
                description="Weekly EMA20/50, RSI and signed-volume setup with prior-year Fibonacci pivots and risk sizing." if positional_core.weekly_yearly(key) else selected[key].description,
                default_interval="1wk" if positional_core.weekly_yearly(key) else selected[key].default_interval,
                name="Weekly NET VOLUME · Yearly Fibonacci" if positional_core.weekly_yearly(key) else selected[key].name,
                implementation_status=(selected[key].implementation_status
                                       if key in positional_scope.EMA_IDS else "dedicated_research" if positional_core.finalized() else "dedicated_paper"),
                risk_rules=(
                    (("Flagship paper EMA: 2% equity planned risk including modeled costs; 3.5% sizing floor; 33.3% position cap. Broker orders remain disabled." if positional_core.enabled() and key == positional_core.PRIMARY or positional_core.finalized() and key == positional_core.MEDIUM else "New paper entries: at most 0.5% equity planned risk including modeled costs; 3.5% sizing floor; 33.3% position-value cap. No fixed allocation."),
                     "All new selected longs require completed NIFTY 50 close >= daily EMA50 and RSI14 >=48; missing evidence blocks entry.")
                    if positional_scope.risk_enabled() else selected[key].risk_rules
                ),
                notes=(*selected[key].notes,
                       "Owner-selected forward paper profile; historical performance is not certified."))
        for key in sorted(positional_scope.PROFILES)
    )
if positional_scope.enabled() and positional_core.finalized():
    STRATEGIES = tuple(
        replace(item,
                indicators=tuple("VOL_SMA_20_PREV" if name == "VOL_SMA_20" else name for name in item.indicators) if item.strategy_id == positional_core.VWMA else item.indicators,
                risk_rules=("Research only; new paper entries are disabled pending review.", "VWMA research uses 2% default risk and the preceding 20-bar volume average; stops are structural.")
                if item.strategy_id not in positional_scope.IDS else item.risk_rules)
        for item in STRATEGIES
    )
_BY_ID = {**_SUSPENDED_BY_ID, **_RETIRED_BY_ID, **_FROZEN_BY_ID,
          **{item.strategy_id: item for item in STRATEGIES}}

# UI choices are separate from historical definitions and exit-only lineage.
# The owner retired all older scanner choices on 14 November 2026.
SCANNER_CHOICE_IDS = frozenset(item.strategy_id for item in STRATEGIES)


def historical_strategy_for_exit(strategy_id: str) -> dict[str, Any]:
    """Private compatibility metadata, only for monitoring existing positions."""
    item = _HISTORICAL_BY_ID.get(str(strategy_id).strip().lower())
    if item is None:
        raise KeyError("Unknown historical strategy")
    return item.to_dict()


def list_strategies(
    *,
    mode: str | None = None,
    source: str | None = None,
) -> list[dict[str, Any]]:
    mode_key = str(mode or "").strip().lower()
    source_key = str(source or "").strip().lower()
    rows: list[dict[str, Any]] = []
    for item in STRATEGIES:
        if mode_key and mode_key not in item.modes:
            continue
        if source_key and source_key != item.source.lower():
            continue
        from scanner.paper_scope import definition

        rows.append(definition(item.to_dict()))
    return rows


def get_strategy(strategy_id: str) -> dict[str, Any]:
    key = str(strategy_id or "").strip().lower()
    item = _BY_ID.get(key)
    if item is None:
        raise KeyError(f"unknown strategy_id: {strategy_id}")
    from scanner.paper_scope import definition

    return definition(item.to_dict())


def list_scanner_choices(*, mode=None):
    return [row for row in list_strategies(mode=mode) if row["strategy_id"] in SCANNER_CHOICE_IDS]


def registry_readiness() -> dict[str, Any]:
    required = sorted({name for item in STRATEGIES for name in item.indicators})
    notebook = sum(1 for item in STRATEGIES if item.source == "user_notebook")
    templates = sum(1 for item in STRATEGIES if item.source == "template")
    return {
        "status": "ready",
        "version": REGISTRY_VERSION,
        "strategies": len(STRATEGIES),
        "user_notebook_strategies": notebook,
        "user_analysis_strategies": sum(item.source == "user_analysis" for item in STRATEGIES),
        "intraday_short_strategies": sum(
            "intraday" in item.modes
            and item.direction == "SHORT"
            and item.paper_eligible
            for item in STRATEGIES
        ),
        "paused_strategy_ids": sorted(_SUSPENDED_BY_ID),
        "frozen_research_strategy_ids": sorted(_FROZEN_BY_ID),
        "research_ema_pivot_scanners": sum(
            item.strategy_id in {row.strategy_id for row in EMA_PIVOT_STRATEGIES}
            for item in STRATEGIES
        ),
        "template_strategies": templates,
        "paper_eligible_strategies": sum(1 for item in list_strategies() if item["paper_eligible"]),
        "required_indicators": required,
        "execution_wiring": "R72.5.6_restart_safe_strategy_paper",
        "paper_execution_wiring": "explicit_validation_plus_R67.2_gate",
        "runtime_persistence_wiring": "sqlite_scan_validation_execution_lineage",
        "scan_started": False,
        "backtest_started": False,
        "paper_orders_created": False,
    }


__all__ = [
    "REGISTRY_VERSION",
    "STRATEGIES",
    "StrategyDefinition",
    "get_strategy",
    "list_strategies",
    "registry_readiness",
]
