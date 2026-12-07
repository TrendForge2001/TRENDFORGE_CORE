# Strategy Basket: price-independent entry eligibility

The owner approved this revision on 7 December 2026: use the next higher pivots
as targets, retain S2/S3 stops and two positions of up to 50% capital each.

The screenshot's 751-stock scan passed 9 stocks through EMA/RSI and 2 through
volume. Both were then rejected solely because the v2 planner demanded an entry
between S1 and R1: BRITANNIA was below S1 and SUNFLAG was above R1.

V3 removes that entry range. EMA proximity, RSI and volume remain unchanged.
For each actual fill, the planner orders all positive yearly levels above the
fill and selects the next two targets that can cover modeled trading costs.
Already-crossed targets are discarded. A very close target that cannot cover
fees/slippage/delivery charges is skipped in favor of the next higher pivot.
Sell half at the first viable target and the balance at the next. If only one
viable target remains, exit the entire position there, without a duplicate
partial exit. Profit targets never fall below the actual fill.

Use S2 as the protective stop if it is positive and below the fill; otherwise
use S3. Missing protection or no viable higher target still blocks a trade with
a specific reason. No ATR levels or extended R4/R5 targets are invented.
The current account policy and actual execution costs are frozen into planning
and checked again at paper admission. Two-position limits, available capital,
market hours, fresh quotes, duplicate protection and the daily loss guard remain.

Regression tests use the supplied BRITANNIA and SUNFLAG prices/levels, pass the
core filters, and open both in a real temporary paper book. BRITANNIA skips its
too-close S1 and uses P/R1; SUNFLAG uses a single R3 target. These are reproduced
inputs, not a claim that a live historical scan or live fills were replayed.

Existing v1/v2 positions retain their frozen target and stop rules. New scans
carry a v3 policy identifier; older saved scans require a fresh scan before they
can be submitted to paper.
