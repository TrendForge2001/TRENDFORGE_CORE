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
