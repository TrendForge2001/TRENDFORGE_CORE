# Expansion research risk revision — v4

This supersedes v3's artificial ATR/8% stop clamps and daily-close Pivot stop. New automated paper entries remain restricted to Short Term NET VOLUME. Existing recorded paper plans are unchanged.

Donchian and MACD retain the native prior-20-session-low structural stop. Reject natural stop distances above 7% at both the signal and actual fill; never clamp or substitute an ATR stop. Both use 1% marked-equity risk including modelled fees and stop slippage, a 20% position budget ceiling and five concurrent positions.

Pivot Reversal retains the reversal-candle-low structural stop and rejects distances below 2% at signal and fill. It uses a resting stop and 1% equity risk sizing, replacing fixed ₹50,000 sizing. Retain the existing two-position limit and 50% position budget ceiling. Actual notional follows distance, fees and integer rounding; ₹25–33k is an approximation, not a fixed allocation.

All three book half the original quantity, rounded down to whole shares, at +1.25R. They require at least two shares. Immediately move the remaining stop to entry × 1.003, rounded upward to the tick. Reject plans where the buffered stop is not below the partial target or the partial is not below the final target. Retain each strategy's native final target. The selected partial alternative is 1.25R, not a yearly R1 target.

The default is `move_stop_after_partial=true`; an explicit research override can disable the lock for controlled comparisons. Daily OHLC uses the existing conservative stop-before-target ordering when touches cannot be ordered. Gaps fill at observed prices and can exceed planned ₹1,000 risk; a buffered stop is not a guaranteed cash breakeven exit.

Reports identify `scanner-expansion-risk-research-v4-natural-stop-partials`, effective sizing, stop rejection counts, partial fills and stop history. Saved v3 research reports remain readable. Frozen v1 paper plans retain their existing management.

MACD is rerun first on the full official NIFTY TOTAL MARKET selection, two years, ₹1,00,000, 12 bps costs and 5 bps slippage per side. The owner's proposed avoided-loss figures are hypotheses, not measured results for the revised chronological simulation.

Paper continues on `tf_netvol_ema_rsi_pivot` only, with its existing sizing. The pre-entry benchmark guard requires completed NIFTY 50 daily close above EMA50 and retains the existing RSI >48 check. The three research variants are not enabled for new paper entries.
