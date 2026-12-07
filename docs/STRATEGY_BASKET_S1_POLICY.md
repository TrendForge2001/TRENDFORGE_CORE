# Strategy Basket S1/P paper policy

Historical v2 policy. The current v3 entry and target rules are documented in
[STRATEGY_BASKET_OPEN_BANDS.md](STRATEGY_BASKET_OPEN_BANDS.md). Existing v2
positions retain the rules below; new entries use v3.

Approved by the owner on 7 December 2026. New scans retain daily close within
1% above EMA20 and EMA50, Wilder RSI14 >50 and volume >SMA20. They do not require
a same-day yearly-pivot touch or minimum 2R. The distinct VWMA strategy is unchanged.

- At or above yearly S1 but below P: entry support S1; sell half at P and the
  balance at R1.
- At or above P but below R1: entry support P; sell half at R1 and retain the
  existing R2/R3 management.
- Stop at S2. Use S3 only when S2 is unavailable or invalid. A stop must be
  positive and below S1. New basket positions have a protective price stop;
  close-confirmed RSI/gap and selling-volume exits remain available.
- No entries below S1 or at/above R1. Recompute the map at the actual executable
  quote, including slippage, and reject targets that cannot cover modeled costs.

The shared paper account allows two positions and up to two entries per scan.
Each basket position uses up to 50% of initial capital including entry fees,
subject to available cash and integer shares. Basket v2 uses equal-capital sizing
instead of the legacy risk-percentage sizing and minimum reward/risk gate.
Other strategies retain their own sizing rules. The account's daily loss limit,
market hours, fresh quotes, duplicate checks and kill switch remain enforced.

Existing basket v1 positions retain their original stop and targets. Existing
positions are not liquidated to satisfy the smaller entry cap. Old or partially
completed basket scans must be replaced with a fresh scan, and are not replayed
under new rules. The changed shared account policy requires fresh qualification
before the saved-strategy research-paper automation is restarted.
