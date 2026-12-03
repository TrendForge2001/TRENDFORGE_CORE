# Review of “TrendForge Re-Audit | 27 Nov 2026”

Reviewed the PDF's 2 December update against its cited revision `cc3fda1`.
The document is evidence and recommendations, not authorization to place orders,
buy compute, suspend services or change credentials. No broker transactions,
Render deployments, plan changes or service suspensions were performed.

## Findings and disposition

| PDF item | Code review and change | Remaining verification or work |
| --- | --- | --- |
| 1. Paper/research memory contention | Paper role rejects research even while idle; Blueprint disables research. Research child address-space budget accounts for cgroup usage and parent reserve. | Apply role/env settings to the running host and measure a full session. The 512 MiB UI/paper footprint still needs observation; isolation does not prove it fits. Choose a separate research host or PC. |
| 2. Blocking workbook parsing | Already moved to worker threads, with expanded ZIP limits in the audited revision. Retained existing implementation. | Existing regression checks retained. |
| 3. Portal secrets and boot sessions | Distinct portal secrets, Kite unlock rate limits and boot-bound sessions already implemented. | Existing owner-approved short portal passwords remain supported. This is a documented exception to the PDF's blanket 32-character recommendation; do not silently overwrite credentials. |
| 4. Default authentication outside Render | The PDF's claim is incorrect for the reviewed revision: `create_app` already enables protection by default. | Existing standalone API regression confirms protected diagnostics and minimal public health. Explicit local opt-out remains possible. |
| 5. Unicode admin headers | Already fixed through byte comparison; retained regression. | No new behavior change required. |
| 6. HTTP headers and public health | Security headers and minimal public health already implemented. | Keep detailed diagnostics authenticated. |
| 7. Render drift and stale services | Blueprint already matched starter/one instance/2 GiB disk/auto-deploy off. Added role and disabled-write defaults. | Verify live configuration. Inspect artifact-bridge/staging references and traffic before suspension; no live usage evidence was gathered for this code-only review. |
| 8. Tooling and indicator registry | Secret tool's direct invocation fix already present. RSI and RSI_14 both use Wilder RSI14; added an alias regression. | Rebuilt bundle fingerprints reviewed against public dependencies and generated hashes; secret gate remains strict. |
| 9. Manual broker writes | Manual route now opt-in and requires global live switch, verified storage and an allowed role. Adds order/daily gross notional caps, LTP deviation and available circuit checks. Submission rechecks switches; claim/budget reservation is atomic. Startup only reads the broker book to reconcile interrupted intents. Legacy configured owner-order hook also requires both switches. | No real orders sent. Unknown/missing/ambiguous matches remain blocked and require broker inspection. Older broker history may be unavailable. Daily notional cap is not a portfolio loss limit. |
| 10. Mixed host roles/docs | Added explicit paper/research/orders/workspace roles with startup checks and admission rules. Added canonical OPERATIONS.md and marked historical guides. | Apply role choices to each running host. Legacy local combined mode is retained. |
| 11. Reverse dependencies | Moved shared admin, request/result, fundamentals, timestamp, disclosure, local-runtime and execution-cost/evidence contracts below API/service consumers. Factory uses the service scanner; API path remains a compatibility import. Added AST import-boundary test. | Existing legacy engine-to-scanner compatibility facade remains intentional. |
| 12. Large API and bundled frontend | Added source-derived stable frontend build ID, deterministic webpack export, rebuilt committed ZIP and CI rebuild/byte-comparison gate. Shared contract extractions reduce coupling. | The large API module remains; further domain-router extraction is maintenance work, not claimed complete here. |
| 13. Deploy interruption | Added IST deployment-window check and release/restart/backup checklist; kept automatic trading rearm disabled. | Dashboard/connector deployments must follow the checklist; this helper cannot intercept those external tools. No deployment was initiated. |
| 14. Resource visibility and alerts | Cgroup v2 totals include children. Track and persist peaks, alert on sustained memory/CPU pressure, and request delivery of restart alerts. | Verify actual notification routing/delivery and cgroup availability after release. An abrupt crash may lose up to the last minute of peak samples. |
| 15. External scheduler dependency | Internal scheduler already runs independently of GitHub Actions. Made its worker flag explicit in Blueprint; added 09:20 missing/degraded morning-evidence alert. | Enable desired persisted automation policy; verify delivery. A down host cannot run its internal clock, so retain external audits. |

## Regression isolation

An autouse test fixture clears the four workload registries before and after each
test. Production registry behavior is unchanged. Boundary tests were updated to
assert the moved scanner service's dependency injection and compatibility import.

## Validation

The implementation is checked with the complete Python suite, scoped Ruff checks,
Python compilation, frontend TypeScript and stock-level tests, production build,
clean rebuild with byte-identical ZIP comparison, and the repository secret gate
including complete reachable Git history. See the task completion response for
final pass counts. No production deployment or live broker acceptance is implied
by these local checks.

See [OPERATIONS.md](../OPERATIONS.md) for exact switches, caps, host placement,
monitoring thresholds, release window and recovery steps.

Final local results: **3,482 Python tests passed, four skipped** under the normal
pytest warning policy with the pinned httpx2 test client. A focused run of the
final safety/watchdog changes passed 64 tests. Nine frontend tests, TypeScript,
production export and clean byte-identical bundle rebuild passed. Scoped lint,
compilation, dependency consistency and diff whitespace checks passed. The full
secret gate passed with zero unreviewed findings; final changed-source checks
also passed. Existing NumPy timedelta deprecation warnings remain in unchanged
backtest/test code; this is not a warning-clean suite.
