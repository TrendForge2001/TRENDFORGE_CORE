# Claude scanner expansion and workability review

The uploaded 14 December report proposed ADX Trend Pullback, MACD Momentum Turn,
Donchian Breakout and Pivot Reversal. All four have already been implemented as
long-only daily research scanners with historical backtests. Their stop/target
plans are recomputed at the actual next observed session open. Paper entry scope
continues to admit the NET VOLUME family only.

The later historical comparison found ADX unprofitable after costs and only thin
edges for MACD/Donchian. Synthetic trigger counts from the uploaded report are not
historical profitability evidence. The new scanners remain research-only.

## Workability diagnostics

- Every new scan records independent pass/fail/unknown counts for each entry gate.
- Cumulative remaining counts show how many stocks pass every condition up to the
  current row; first-failure counts locate the first recorded failed condition.
- Diagnostic gate order is fixed per strategy. These counts do not imply that the
  evaluation engine runs conditions in that order or establish causal performance.
- Warm-up, unavailable and stale data counts accompany technical qualification.
  Missing evidence is unknown, not a failed market condition or an implied pass.
- Technical qualification and recorded entry eligibility are separate. Paper
  admission still checks account state and capital at the actual fill.
- Child scan summaries aggregate by strategy across the entire selected universe.
- New Excel scan reports include an Entry Gate Breakdown worksheet. Saved scan
  details can derive the summary from existing recorded gate values without
  rewriting saved signals, reports or trades. Rechecks remain labelled separately;
  the summary is explicitly the original scan.

## Allocation and rule decisions

The owner's confirmed account is ₹100,000 with two ₹50,000 positions including
entry fees. The report's suggested five or six simultaneous positions is not
compatible with that allocation, so this release retains two positions.

Net Volume's existing thresholds, RSI alternative confirmation, S2/S3 stops and
minimum reward/risk are preserved. Any gate loosening or promotion of research
strategies requires separately specified rules and historical validation; the
report itself leaves those choices open.
