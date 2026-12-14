# Backtest review corrections

The attached comparison covered three historical strategies (ADX Trend Pullback,
MACD Momentum Turn and Donchian Breakout). Its registry version was not proof
that those trades ran NET VOLUME. The newer daily research scanners remain available for historical experiments;
they cannot create paper entries. Historical exports remain readable.

## Implemented

- Both NET VOLUME variants and each daily research scanner use one shared account across the full requested
  universe. Fetching/staging candles does not create separately funded accounts.
- Research workers replay staged indicator rows from private scratch storage,
  retaining daily OHLCV for alignment. The streamed candle budget remains bounded.
- New NET VOLUME and daily research scanner service runs use ₹100,000 capital, two concurrent positions and
  a ₹50,000 budget per position including entry fees. Shares round down. A run
  cannot shrink an underfunded trade or enlarge a single signal to the whole account.
  This replaces the previous 0.5% risk-sizing cap for this profile only.
- S2/S3 stops, actual-fill reward/risk admission, signal conditions and target
  logic are unchanged. Existing paper positions are not modified.
- The launcher displays the actual two-position policy and hides the inapplicable
  percentage-risk field for these fixed-allocation research runs.
- Reports retain original signal indicators/checks, initial stop derivation,
  pivot/target levels, allocation budget and planned initial risk, when recorded.
- Individual and consolidated Excel exports include recorded daily equity/cash/
  exposure, allocations, exclusion reasons, rejection counts and bounded samples.
- Consolidated exports identify strategy IDs, account capital, account scope and
  return on summed initial capital. Separate accounts' drawdowns are not combined.
  Gross-before-friction and gross-after-slippage accounting are explicitly labelled.

## Validation limits and further experiments

This is alignment of sizing and native strategy rules, not a claim of full parity
with live paper admission (for example index regime, quote freshness, session
windows and account loss guards). Historical membership is not verified as
point-in-time. No benchmark return is manufactured when none was recorded.

The review does not establish which new MACD regime/liquidity thresholds or
Donchian stop/time-exit settings improve unseen returns. Those remain hypotheses
for chronological out-of-sample experiments, rather than production rule changes.
New backtests are needed to measure these corrections; old workbooks are not
rewritten and their profits cannot be transferred to NET VOLUME.
