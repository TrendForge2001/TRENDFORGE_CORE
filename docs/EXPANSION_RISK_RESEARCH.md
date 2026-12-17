# Expansion research risk revision

The December 17 owner review changes historical research, with new paper entries restricted to Short Term NET VOLUME (`tf_netvol_ema_rsi_pivot`). It does not revise frozen plans for positions already open.

## Donchian and MACD

Each strategy uses its own single shared research account across the selected universe. Default capital is ₹1,00,000, with five concurrent positions, 1% of marked equity planned risk per entry, and a 20% position budget cap. Integer quantity is the smaller of the risk-supported quantity and the budget-supported quantity. The budget includes entry fees; modelled stop risk includes both fees and exit slippage. The position budget shrinks with losses and does not grow beyond 20% of initial capital. A gap can exceed planned risk.

The current native stop reference is the preceding 20-session low, not S2/S3. For research, distance from the actual slippage-adjusted entry is the smallest of native distance, twice the signal candle's ATR(14), and 8% of entry. ATR uses the existing simple moving average of true range. Stop prices round upward to the tick so the cap cannot widen through rounding. Missing ATR blocks entry. MACD retains 1.5R targeting; Donchian retains the larger of 2R and its channel projection. Both recompute targets from the revised risk at the actual fill.

The API permits account overrides for these two research strategies. Five slots are not enabled for other strategies or paper accounts. Each export records the effective profile and `scanner-expansion-risk-research-v3` version.

## Pivot Reversal

A native signal-candle-low stop must be at least 1.5% below entry. Check this at the signal and again at the actual fill. A breach of the reference during the session does not execute a stop. A completed daily close at or below the reference schedules an exit at the next observed open, including slippage. Standing profit targets remain active intraday. End-of-test liquidation remains explicitly labelled and is not counted as a target fill. This is a conditional exit reference, not a guaranteed maximum loss.

## Verification and comparison

Re-run Donchian and MACD over the full official NIFTY TOTAL MARKET membership for two years, with ₹1,00,000 each, 12 bps transaction costs and 5 bps slippage per side. Compare trade count, target versus end-of-test exits, risk per entry, equity drawdown, holding time, fee drag and rejection counts. New results do not establish out-of-sample profitability. The supplied loss statistics are the owner's analysis; no source workbook accompanied this revision.

The opt-in release probe submits the two research jobs to the private research host once, using a durable consumed request ID. It cannot send broker orders. It validates official membership before submission and keeps the existing small default connectivity check when no research comparison is selected.
