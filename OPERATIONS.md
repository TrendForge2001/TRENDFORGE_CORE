# TrendForge operations

This is the current operating guide. Older release documents describe historical
configurations; they do not override this guide or current environment settings.

## Host placement

| Role (`TRENDFORGE_ROLE`) | Allowed work | Required configuration |
| --- | --- | --- |
| `paper` | Paper controls, restored positions and exit monitoring | `TRENDFORGE_CLOUD_PAPER_EXECUTION=true` on Render; research disabled; broker writes off |
| `research` | Read-only research/backtests on a separate host or PC | Cloud paper execution false; manual live orders false |
| `orders` | Explicit owner-confirmed manual orders | Cloud paper execution false; both manual and global live switches required |
| `workspace` | Workspace without paper/research execution admission | Both execution services off |
| `combined` | Legacy local development/testing | Do not use on the 512 MiB production paper host |

The Blueprint specifies `paper`, disables research and manual/live trading, and
keeps the internal operations worker enabled. Updating render.yaml alone does
not update an already-running service: apply and verify these settings at release.
When the role is omitted, cloud paper configuration implies `paper`; other legacy
local configurations use `combined`. Explicit roles are preferred.

Paper hosts reject research admission even while idle. Run research separately;
never enable it on the 512 MiB paper host to work around an admission error.
Research subprocess address-space limits are capped by available cgroup memory,
with 64 MiB reserved and a minimum 256 MiB headroom check. Virtual address limits
are a secondary safeguard, not a guarantee on resident memory. Native libraries
can require more virtual space than their resident footprint; insufficient budgets
fail the job rather than weaken the limit. A larger research host may be needed.
Do not increase the paid Render plan without an operator decision.

## Manual orders

Manual live orders and the legacy configured owner-order test default off and require **both**
`TRENDFORGE_MANUAL_KITE_ORDERS=true` and
`TRENDFORGE_LIVE_TRADING_ENABLED=true`, a permitted role, Render and verified
persistent storage. The paper boot path deliberately forces global live trading
false. Use a separately configured `orders` host for manual live execution.

Default limits are ₹25,000 per order, ₹100,000 gross submitted notional per IST day
and 5% deviation from the latest traded price. The optional overrides are
`TRENDFORGE_MANUAL_MAX_ORDER_VALUE`, `TRENDFORGE_MANUAL_MAX_DAILY_VALUE` and
`TRENDFORGE_MANUAL_MAX_PRICE_DEVIATION_PERCENT`. They must be finite positive
numbers. Buy and sell values both consume the gross daily budget; this is not a
net exposure or portfolio loss limit. Submitting, unknown and accepted intents
reserve budget. Known preflight failures and broker rejections do not. Quotes,
price/circuit bounds when supplied by Kite, account, instrument, lot/tick size,
expiry, trading window and both switches are checked before submission.

Startup recovery only reads the broker order book. It can match interrupted
intents by account, unique tag and order details; it never resubmits an order.
Missing or ambiguous matches remain blocked, including when an older order is no
longer in Kite's daily order book. Verify those directly with the broker before
any new intent. Never reset `submitting` or `unknown` to `review` to retry a POST.

## Release window and restart recovery

1. Batch reviewed changes into a release, normally at most one deployment a day.
   Run tests, the secret gate and the workbench rebuild check before release.
2. Run `python -m scripts.check_deploy_window` immediately before initiating a
   deployment. It rejects weekdays from 08:45 inclusive to 15:45 exclusive IST,
   conservatively including holidays. Dashboard/connector deployments must also
   follow this rule; the helper cannot intercept external deployment tools.
3. Stop new paper entries, inspect open positions and the exit monitor, and take
   a verified SQLite online backup. A persistent disk deployment causes downtime;
   do not assume zero-downtime replacement.
4. Keep Render auto-deploy off and a single instance. Deploy the reviewed commit,
   applying the role/environment changes above. Never delete or replace the disk
   to clear a failed storage readiness check.
5. Verify the exact release SHA, minimal public health, authenticated diagnostics,
   persistent-storage proof, restored positions, exit monitor and restart alert.
   Update/check the Kite token using a read-only session probe.
6. Log in again after restart. Review positions and explicitly press Start when
   appropriate. Sessions invalidate on boot; entry automation must not auto-arm.
   For rollback, restore the prior code first and inspect schema compatibility
   before considering any database restore that could erase newer ledger entries.

## Monitoring and schedules

Authenticated runtime pressure diagnostics include process usage and cgroup v2
container memory/CPU totals, covering child processes. Peaks are persisted to
`settings['runtime.pressure.peaks']` once a minute when the database is available.
An abrupt crash can lose the last minute of observations. Alert after ten minutes
at ≥85% memory limit or ≥80% CPU quota; notification cooldown is thirty minutes.
Restart and pressure alerts request delivery through configured notification
channels; delivery still depends on valid channel credentials and routing.

The in-process market-day scheduler polls every 60 seconds by default and is
independent of GitHub Actions. Keep `TRENDFORGE_OPERATIONS_WORKER_ENABLED=true`
and enable the desired persisted operations policy. The GitHub workflows provide
a second trigger and audit. A 09:20 IST watchdog alerts on missing/degraded morning
evidence after its configured window. It never starts trading. A stopped host
cannot run its internal watchdog; retain external audits/monitoring.

## Credentials and service cleanup

Admin API authentication remains on by default even outside Render. Disable it
only for explicit isolated local development. Use separate owner-login, Excel and
Kite-window secrets. Existing owner-approved short portal passwords remain
supported; machine API keys keep their existing minimum-length requirements.

Before suspending the old artifact-bridge or staging services, inspect recent
traffic, cron/workflow references and dependent clients, record a rollback path,
and confirm they are unused. The PDF alone is not sufficient evidence that a
running service can be removed. No service was suspended or plan upgraded by
this code change.
