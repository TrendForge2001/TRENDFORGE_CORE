# Positional paper selection and history-window correction

The owner selected four forward-paper profiles. This is an execution selection, not certification of the supplied historical profit factors. The four source workbooks behind those positive metrics were not attached to this request, and prior saved runs must not be treated as equivalent without matching universe, window, signal timeframe, policy version and costs.

| Strategy | Universe | Completed signal timeframe | Paper sizing |
| --- | --- | --- | --- |
| `tf_medium_ema50_100` | NIFTY 50 | Daily; canonical long-term positional profile | Existing canonical risk policy and shared-account limits |
| `tf_long_ema100_200` | NIFTY 50 | Daily; canonical long-term positional profile | Existing canonical risk policy and shared-account limits |
| `tf_daily_vwma20_50_rsi_fibonacci_yearly` | NIFTY 500 | Daily | Risk-based; shared-account limits |
| `tf_netvol_ema_rsi_pivot` | NIFTY 500 | Completed weekly | Existing ₹50,000 budget including entry fees |

Only one shared account is used. Existing capital, position, cost, fresh-quote, market-session and duplicate-symbol checks remain in force. No broker orders are enabled. VWMA retains its native conditional exits; a conditional support reference does not guarantee a capped realized loss through gaps. Weekly NET VOLUME retains the canonical short-ID monthly Fibonacci reference, 4%–7% natural stop window, partial profit and post-partial stop rules. Changing daily to weekly signals does not implicitly change monthly pivots to annual pivots. It can enter only on the next configured trading session after the observed completed week. Paper fills use observed fresh quotes and may differ from research opening prices.

The four losing daily strategies (`tf_pivot_reversal`, `tf_macd_momentum_turn`, `tf_donchian_breakout`, `tf_adx_trend_pullback`) are frozen for new scans, backtests and paper entries when the selected profile is enabled. Their definitions remain available for historical report and existing-position exit lineage. Automatic research probe/retry commands must be cleared on both services during deployment. No new ADX backtest is requested by this change.

## History bug

The old alignment code computed `max(first_observed_candle)` across eligible stocks before choosing a common observed calendar. A recent listing with at least 60 bars could therefore truncate all older constituents, even if most had two years of data. This is a confirmed code defect consistent with the reported June start; the precise constituent responsible in each supplied run has not been identified from a source workbook.

Portfolio runs now select the longest observed calendar before grouping exact matches. Shorter listings and missing-calendar stocks are explicitly excluded; no candles are forward-filled or silently removed from position-management history. Reports disclose requested start, actual start/end, actual bar count and whether the requested start is covered within a seven-calendar-day boundary tolerance. A genuinely short provider response is reported as incomplete rather than represented as a full two-year result. This remains a strict common-calendar portfolio engine; excluding short-history names introduces a sample restriction that must be considered when comparing results.

Earlier six-month results are not rewritten or relabelled as two-year evidence. Positive historical expectancy, regime-filter benefits and any forecast trade-count improvements require separate matched out-of-sample evaluation.

## Activation

`TRENDFORGE_POSITIONAL_PAPER_ENABLED=true` activates the selected catalog and freezes the four daily strategies. Production uses one replay-resistant `start_positional_paper` command after normal execution-readiness checks. The flag defaults off for historical compatibility; durable position plans have distinct versions and remain restorable independently of the current entry scope.

## Approved risk-control deployment (22 December 2026)

The owner chose the recommended first phase: retain all current structural stops, profit targets and universes; leave NIFTY 100/200 comparison for separate research. No stop-band or target experiments are silently activated.

For new selected paper entries only, `TRENDFORGE_POSITIONAL_RISK_ENABLED=true` activates registry `strategy-v23-positional-risk` and a separately versioned risk policy. Every selected strategy, including weekly NET VOLUME, uses at most 0.5% of marked equity as planned risk, a 3.5% sizing-distance floor, and a 33.3% maximum position value (or a stricter account limit). Fees, modeled adverse stop slippage and delivery charges reduce whole-share quantity. A sizing floor never shifts the actual structural stop. Fixed ₹50,000 admission is removed for these new plans. There is no automatic increase to 1.5%–2%.

All four profiles require current completed NIFTY 50 daily data with close >= EMA50 and RSI14 >=48. Missing/stale evidence blocks new entries. A server-owned short-lived index cache is invalidated when the completed session changes. Automated admission and the final supervised paper-opening boundary both enforce the gate and quantity limits. Entries below ₹100 are rejected across the selected profiles. Entry gates do not apply to exits.

Previously saved plans keep their recorded stops, partial targets, final targets and conditional exits, including the old allocation metadata for audit/restore purposes. Previous historical backtests are not relabelled as executions of the new paper policy. This patch does not establish reduced realized losses; gaps or conditional-stop delays can exceed planned risk.

## Owner-selected positional core (24 December 2026)

The latest request supersedes the uniform 0.5% ceiling for **new EMA100/200 paper entries only**: this primary strategy now permits 2% planned risk of current equity, including modeled costs. EMA50/100, VWMA and weekly NET VOLUME retain 0.5%. All retain the 3.5% sizing-distance floor, 33.3% position-value cap, current universes, one shared account/two slots and completed NIFTY 50 EMA50/RSI48 gate. Primary priority applies among simultaneous basket candidates; it does not close or displace existing positions. Broker execution remains disabled. Native EMA stops and exits are unchanged; gaps can exceed planned risk. The latest per-strategy reward-to-risk admission and report readability updates are preserved.

With all three positional flags enabled, registry `strategy-v24-positional-core` retires new daily NET VOLUME entries and fixes the short strategy ID to **weekly EMA20/50 with prior-year Fibonacci pivots**. New research uses 0.5% default risk (explicit research range 0.5%–2%), a 33.3% cap and native partial stop lock. New paper uses 0.5%; fixed ₹50,000 allocation is removed from both paths. Existing monthly/v1/v2 plans remain independently restorable with their recorded exit lineage. This new yearly configuration is not a relabeling of the earlier profitable weekly report.

The supplied long-strategy figures describe 45 independent ₹1 lakh accounts (₹45 lakh total), not the drawdown or return of a single ₹1 lakh shared account. A one-use private research task reconciles stored source fills and then submits two comparisons using the exact saved source account memberships, capital, costs, five-year window and 2% risk: EMA50/100 with native exits, and EMA100/200 with `move_stop_after_partial=true`. The latter is a research-only experiment, not an automatic paper exit change. The engine's lock is its native entry-level stop; costs/gaps mean this does not guarantee a profitable exit. New NET VOLUME historical reports disclose that the live index gate is not replayed. No research result automatically promotes broker trading.

Validation: 114 targeted tests passed after integrating the current reward-to-risk policy, including next-observed-session execution, fee-aware risk caps, yearly pivot selection, frozen-plan restoration, matched partition retention and replay-resistant research scheduling; frontend production build passed. Full repository CI runs after push. The pre-existing Pillow GHSA-rr9w-vmjp-9cg9 advisory remains unpatched upstream (latest release 13.0.0); its audit is retained without suppression.

## Gemini finalization: v25 positional flagships

The owner's latest report selects EMA50/100 and EMA100/200 for new paper entries, both at 2% planned risk, with their native partial-stop locks OFF. `TRENDFORGE_POSITIONAL_FINAL_ENABLED=true` (together with the existing three positional flags) activates registry `strategy-v25-positional-flagships` and frozen risk version `positional-flagships-risk-v4`. Existing v1/v2/v3 positions retain their recorded risk and exit lineage. VWMA and weekly NET VOLUME remain available for research and held-position monitoring, while new paper entries are blocked. The 33.3% paper position cap, 3.5% sizing floor, ₹100 paper entry floor and existing paper universes remain in place.

The paper index gate already existed in v24. New historical tests of the two EMAs and VWMA now replay its rule: preceding completed NIFTY 50 close >= daily EMA50 and RSI14 >=48. The entry-day close is never consulted; missing expected index sessions reject entries without forward filling. Index-fetch failure blocks the backtest. Reports record the gate version and timing, in addition to complete engine rejection counts. Entry gating never suppresses held-position exits.

VWMA research defaults to 2% risk and uses `SMA20_prev`, computed from the preceding 20 completed bars. Its new exit version is `daily-vwma-yearly-v4-prior-volume-native-exits`, recorded in report provenance. New research ignores `BEARISH_SETUP_EXIT`, retaining the native conditional RSI/gap and selling-volume/support exits and annual targets. Old saved VWMA plans continue to use their original inclusive volume average and exits. Research risk overrides are supported; a higher risk budget does not guarantee that every whole-share/partial-exit rejection disappears.

A private, one-use research intent reviews the three saved reports and submits new tests with their exact saved account memberships, capital, costs and five-/two-year periods. The two flagship requests force `move_stop_after_partial=false`. Jobs are journaled individually and never replayed automatically after ambiguous submission. These tests bundle the requested corrections and use the current historical window; they do not claim to isolate each change's incremental effect or guarantee improved P&L. VWMA is not automatically promoted after completion. Current paper universes are retained; the report's final action plan does not request removing historically profitable sub-₹100 research trades or trimming the matched research universe.

Validation includes full legacy compatibility coverage and dedicated tests of both flagship canonical plans, cost-aware risk limits, manual entry rejection for research-only plans, old-plan restoration, previous-session index gating, missing data, shifted volume, recorded VWMA report versions and replay-resistant three-job scheduling. No broker trading is enabled.
