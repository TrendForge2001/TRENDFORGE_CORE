# Gemini five-strategy revision

Implements the latest supplied Gemini analysis of the five NIFTY 50 backtests.
This is a rule change, not a claim that the revised strategies are profitable.

| Recommendation | Implemented choice |
| --- | --- |
| Scale EMA50/100 and EMA100/200 positional sizing | Default 2% planned equity risk, the lower end of Gemini's 2–2.5% range; maximum three positions and a 33% equity cap per stock. Lower cash/position limits still apply. Explicit research risk overrides remain possible up to 2%. |
| Avoid premature positional bearish exits | Disable BEARISH_SETUP_EXIT for the two positional strategies. Keep yearly partial profits and other support/RSI/volume exits. |
| Prevent micro-stop oversizing | All three targeted swing strategies reject actual fill-to-structural-stop distances below 2%. Sizing uses at least 3.5% of entry, plus modeled costs. The structural stop is not widened to achieve the floor. |
| Quarantine bullish EMA20/50 pivot | Catalog lifecycle RESEARCH, paper eligibility false, and server-side admission rejection. Research scans/backtests remain available. |
| Improve pivot headroom and stop | Research plans require at least 1.5 effective R and 4% upside; independent research also checks cost-adjusted headroom. Use a hard price stop rather than wait for a daily-close stop. |
| Take swing partial profits | RSI-volume EMA20/50 and VWMA9/26 models book half the integer shares at 1.5 effective sizing R, then move the remaining stop to breakeven. At least two shares are required. Odd quantities leave the extra share in the remainder. |
| Filter long swing entries by index | The two RSI-volume swing strategies require completed NIFTY 50 close > daily EMA50. Fetch the index independently; exact IST session joins, 50-bar warm-up, and missing-index/session rejection prevent a bullish default or forward-filled evidence. |

`approved-horizon-strategies-v3-gemini-loss-controls` identifies new plans.
The registry and frozen admission policy versions also advance to invalidate old
validation evidence. Existing v1/v2 paper positions retain their original plans,
exits and restoration behavior. Historical regression fixtures explicitly replay
v2; separate tests cover revised execution and admission.

Paper protection is implemented in the paper engine, not as a live broker order.
A gap or delayed quote can fill beyond the stop or breakeven reference. Partial
and full exit fees remain in the ledger and backtest returns. Price OHLCV volume
is a proxy; this revision does not claim access to buyer/seller aggressor volume.

The paper account's daily-loss, cash, position-count and execution-window limits
remain active. The positional pair's strategy risk replaces the old 0.5% staged
risk allowance for those two strategies only. This may reach the account's daily
loss guard sooner. Other strategies retain their previous account risk limits.

Changing rules invalidates prior validation; no historical failure is relabelled
as a pass. Deployment does not start paper automation or enable broker writes.
A fresh completed-data validation is needed before supervised use. Research is
still disabled on the production paper host and should run on a separate host/PC.

Validation: 3,495 Python tests passed, four skipped under the repository's normal
warning policy. Existing NumPy timedelta warnings remain. Nine frontend tests,
TypeScript, production export, byte-identical bundle rebuild, scoped lint,
compilation, dependency consistency, and the complete-history secret gate passed.
These checks verify implementation behavior; no fresh live-market profitability
result or live broker order is claimed.
