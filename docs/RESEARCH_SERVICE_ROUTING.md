# Research routing fix

The paper host has a 512 MiB compute plan and intentionally rejects local research.
The earlier isolation release did not connect a research destination, so Queue
backtest returned an execution-role error. This change adds the missing routing.

The owner workbench forwards research submissions, polling and downloads to a
separate authenticated API. Paper/order routes remain local. Browser cookies and
local administrative headers never travel upstream. A separate research key is
server-only; downloads stream through the proxy. Requests are never retried after
a transport error because the remote service may already have queued a job.

Configuration on the paper service:

- `TRENDFORGE_RESEARCH_API_HOSTPORT`: Render private `hostport`, for example a
  service hostname and port, obtained from the Blueprint reference.
- Alternatively `TRENDFORGE_RESEARCH_API_URL`: an HTTPS origin for an existing
  research host. Configure only one destination.
- `TRENDFORGE_RESEARCH_API_KEY`: the destination's administrator key, minimum
  32 ASCII characters. It must never be sent to the browser.

The approved configuration is in `render.yaml`. It preserves the
paper service and adds one private `trendforge-research` service in Oregon with
1 CPU, 2 GB RAM and its own 2 GB disk. It generates a distinct research credential
on the paper service and references it from the research service. Kite credentials
are referenced from the paper service; no secret values are in source. The owner approved this configuration and deployment. The existing Blueprint
remains the only manager of the paper resource.

Current published compute/disk prices imply approximately US$25.50/month extra,
before tax or other usage charges. A running, reachable PC/research server can be
used instead through the HTTPS origin setting. The owner approved the additional recurring cost and deployment on 7 December.
The research resource will be provisioned through the existing Blueprint.

After approval: validate the proposal with Render, review its resource plan,
apply the approved resource changes, and verify the private host, role, API
credential, storage and Kite access. The research role initializes storage-recovery
verification on standalone API startup. If the first fresh disk boot reports
`restart_required`, restart the research service before connecting production
traffic and verify recovery. Never restart it during an active research job.
Use a real queued backtest and report download to verify the complete route.

Render `fromService` environment references refresh on Blueprint sync, not on each
source-service environment update. When rotating the Kite token, sync the
Blueprint or update the research service too, and confirm its read-only Kite
session check. These settings do not authorize broker writes or start trading.

Saved local reports remain on the paper disk. A missing remote batch detail falls
back to the local report. Use `archive=local` on the batch list to inspect that
archive explicitly; the default connected view shows remote research jobs.

The current proxy tests cover forwarding, query parameters, downloads, credential
separation, local archive fallback, invalid origins, CSRF/route rejection and
unavailable upstreams without automatic resubmission. Platform validation uses the Render plan API before approval. The CLI is not
installed here, and the public schema URL returned HTTP 403. YAML and cross-service
references are checked locally against the retrieved current specification.

## Paper and basket follow-up

Basket scans and saved basket state stay on the paper host: an opted-in completed
basket must reach the same database and admission guards as the paper account.
Forwarding this endpoint to research previously rejected `send_to_paper=true`.
Historical qualification now runs on research compute using the frozen paper
account policy. The private validation endpoint cannot submit orders. Paper
monitors read its current result with a five-second cache; connection failures
block qualification instead of reusing stale evidence. The original conservative
restart rule remains: a deployment leaves new paper entries off until an explicit
operator start, and revised strategy rules require fresh validation.
