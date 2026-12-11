# Render paper host and bounded research

Owner decision: Render is the paper execution host; stop the PC executor before
pressing Start on Render. The cloud session cannot inspect or stop that PC.
The Render book is separate; PC trades and reports are not imported or merged.

Canonical mobile browser page:
<https://trendforge-core.onrender.com/app/paper_session>.
Sign in using only the webapp access key. API authentication stays in the
server environment. The page requires explicit
confirmation that the PC executor is stopped and the intended book is Render.
Start/Stop and emergency kill controls operate on the server. Closing a mobile
browser does not stop its backend. A server restart always resets automation OFF.

## Deployment configuration

The existing Dashboard-managed service, single instance, paid compute and disk
remain authoritative. Keep the existing database and recovery proof. Set
`TRENDFORGE_CLOUD_PAPER_EXECUTION=true` to opt in to the new startup bootstrap.
It validates the mounted existing database and two-boot recovery evidence, holds
an exclusive book lock, applies the existing shared paper policy and forces real
broker writes OFF. Missing or mismatched storage evidence blocks startup rather
than initializing a new book. The standard `uvicorn start:app` entrypoint stays.
Keep `WEB_CONCURRENCY=1`; the lock rejects multiple server workers.

Paper policy: ₹100,000 starting capital, zero fixed reserve, three open positions,
six new entries per IST day, daily loss based on realized plus open losses at 3%
with the existing realized-loss guard. Existing per-trade risk and sizing limits
remain. Paper statements exclude simulated costs/slippage; historical backtests
include them. Backtest/paper allocation parity remains a separate open item.

## Sequential research

On Render, stock lists and optional same-horizon strategy groups split into
independent accounts: at most 50 stocks and a 50,000 observed-candle budget per
child, with planning headroom. One worker executes children sequentially in
isolated subprocesses; the three-request queue and 30-minute child timeout remain.
At most 256 children form one campaign. Unexpected observed history over budget
fails that child explicitly; it does not silently drop stocks.

Each child saves its entry/exit or scanner report. The parent saves a compact
CSV/Excel index only when all children complete. Child results are independent
portfolios, not summed full-universe P&L. Cancel stops current/future children;
already completed child reports remain available. Restart does not replay work.
Heavy research cannot start while paper automation/validation is active, and
paper Start/validation wait until admitted research finishes or is cancelled.
Stop and emergency controls remain available during failed/slow Start attempts.

The backtesting-period dropdown and two primary Scan/Backtest actions remain.

## Kite and timestamps

Kite preparation includes authenticated session/history/quote checks and a
read-only quote-based order preview. Preview checks the current NSE equity
instrument, tick/lot, fresh quote and protective-level direction. It cannot place
orders; live-money risk admission, confirmation/duplicate control, reconciliation
and protective-order lifecycle remain pending. Do not enable real broker orders.

Binary exchange epochs now decode directly to aware Asia/Kolkata timestamps,
independent of the Render host timezone. REST history uses explicit IST request
windows. Exchange quote/bar timestamps remain distinct from server event clocks;
daily candle dates do not establish intrabar fill times.

## Acceptance boundary

Release CI verifies synthetic research at the actual paid plan's 0.5 CPU/512 MiB,
restart/archive recovery,
390×844 mobile sign-in/Start/Stop/kill controls and no broker clients in those
fixtures. Deployment checks verify exact SHA, public UI/liveness and actual disk
recovery. These checks do not establish fresh in-session quotes, completion of
the owner's full current-catalog validation, or successful real-market paper
fills. Current daily Kite authentication and all existing readiness gates must
pass before entries. Never bypass a gate to show an active status.

## Daily Kite session for the separate research host

Update the Kite access token on the paper web service, using the same API key
as the research service. On Render, the paper host validates and synchronizes
that session to the private research host at startup and before new Workbench
research jobs. Existing report downloads and job cancellation need no token.
A failed handoff blocks submission and asks the owner to reconnect Kite; it
does not create a doomed batch or silently fall back to another data source.

The protected research-only endpoint validates the session with Kite before
updating the in-memory provider and the environment inherited by isolated
workers. Tokens are not stored in batch requests, reports, or browser responses.
The API secret and all execution permissions remain unchanged. A research-host
restart clears the in-memory rotation; the next submission synchronizes it again.
Already failed batches stay in history; submit a fresh scan after reconnecting.

## Net Volume strategy variants

| Strategy | Trend EMAs | Fibonacci reference |
| --- | --- | --- |
| Short Term NET VOLUME | 20 / 50 | Previous completed calendar month |
| Long Term NET VOLUME | 50 / 100 | Previous completed calendar year |

Both retain the existing RSI, signed-volume, pivot reclaim, reward/risk,
protective-stop and staged-target rules. A long-term distribution exit uses
EMA50 as its fast EMA. Reference levels are fixed from completed periods;
current-month OHLC never contributes to that month's pivots.

Paper trading selects one variant at a time, with separate position sections
and the same shared account: at most two open positions and a ₹50,000 budget
per trade. Stop entries before changing the selected variant. Existing positions
retain their saved plan; v7 positions keep their yearly references. New scans
use the v8 monthly/yearly policy, so prior saved scans cannot admit new entries.

## Net Volume S2/S3 stop correction (v9)

New Short Term and Long Term Net Volume plans use one tick below S2 when it is
positive and below entry; otherwise they try S3. They never substitute a nearer
EMA, P, S1 or R1 to pass the first-target 1.5R test. That test is evaluated on
the completed signal candle and checked again against the actual paper fill.
Monthly and yearly reference periods, other momentum rules, fixed ₹50,000
allocations and the shared two-position limit remain unchanged.

Saved v4–v8 positions retain their recorded plan. Older saved scans must be
rerun under v9 before admission. The UBL entry recorded on 11 December 2026 is
a regression fixture: v8 restores its ₹1,299.70 R1 stop, while v9 rejects it
because the S2 stop leaves less than 1.5R to the first target.

`paper_price_exit` log events correlate stop exits with trade ID, raw price,
modeled fill, poll start, observation time, previous poll and provider quote
time when supplied. They record the observed breach, not the unknown first
market tick crossing the stop. Accounting verification is explicitly scoped
to fills; a hard stop's report note no longer describes a conditional exit.

## Additional report reference levels and report recovery

R4/R5/R6 use P + range × 1.272/1.618/2.0; S4/S5/S6 use the matching subtraction.
Here range = prior-period R3 − P. Only positive, finite reference levels are
shown. These custom extensions do not replace the first normal target, change
entry eligibility, or activate automatic trailing. Monthly/yearly periods follow
the selected strategy. Report indicators, chart references and basket trade-plan
views expose the additional levels.

Temporary/unavailable stock reports have a 15-second negative cache rather than
a five-minute cache. Successful completed-candle reports retain the normal cache.
Provider errors are classified into bounded public diagnostics without printing
upstream response bodies or credentials. Legacy bulk validation cannot auto-start
on the paper host; research belongs on its dedicated service.

An explicit one-use `TRENDFORGE_STOCK_REPORT_PROBE_ID` enables a read-only live
acceptance probe after startup readiness work. It checks both report horizons
for `TRENDFORGE_STOCK_REPORT_PROBE_SYMBOL` (default UBL) and RELIANCE, logs only
availability/count diagnostics, and submits no orders.
