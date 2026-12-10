# ChatGPT Sites and separately hosted operator panels

The Python application stays the source of truth for ingestion, queue,
review, exports and persistence. The existing HTML panel remains available
at /. A separate optional server-to-server API allows another authorized
frontend (including a ChatGPT Site) to display status and manage orders.
It is disabled by default and does not expose CORS or iframe permissions.

## Deployment choices

| Mode | Backend | Panel | Needs the original PC on? |
| --- | --- | --- | --- |
| Local trial | PC, temporary Cloudflare HTTPS for Meta | Built-in panel | Yes |
| VPS | Docker + Caddy + persistent SQLite | Built-in panel | No |
| Split panel | PC or VPS | Private Site calling backend API | Only with PC backend |
| All-in-Sites | Unverified runtime port | Site | Target: no |

A VPS can host both existing components already: users open the HTTPS URL
in a browser; they do not need remote desktop access. For demonstrations,
use a private Site or the built-in panel with synthetic orders only.

ChatGPT Sites provides hosted web applications, persistent storage, secrets,
and supported scheduling features. Current documentation does not establish
that arbitrary FastAPI processes, openpyxl and permanent workers run unchanged.
The full-hosted option is an exploratory port, not a supported deployment yet.
Private service tunnels documented by OpenAI are being rolled out to eligible
Enterprise workspaces; do not assume access on a personal plan. For the
synthetic trial, use a backend URL reachable over HTTPS, with authorization.

Official references (checked 2026-11-28):
- [Creating and using ChatGPT Sites](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites)
- [Private service tunnels](https://help.openai.com/en/articles/20001606-connecting-chatgpt-sites-to-private-services-with-tunnels)
- [Sites data protection](https://help.openai.com/en/articles/20001340-complying-with-data-protection-laws-for-chatgpt-sites)

## Enable the optional API

In the backend's private .env, set SITE_API_TOKEN to an independent random
secret of at least 32 ASCII characters without whitespace. Generate locally
with Python's secrets.token_urlsafe(32), do not put it into a prompt or source.
Keep SITE_API_ALLOW_ORDERS=0 initially: only status is available.
Set SITE_API_ALLOW_ORDERS=1 deliberately on a synthetic demo instance to
enable catalog, orders, review decisions and export. That permission grants
access to raw order messages and customer identifiers; it is not suitable
for sharing with untrusted viewers. Restart the backend. Remove the token
and restart to disable the API. Never reuse the OpenAI or Meta credentials.

Configure a private Site with server-side runtime secrets:
MEP_BACKEND_URL (HTTPS base URL) and MEP_SITE_API_TOKEN (matching token).
The Site's server-side endpoints must call the Python API using
Authorization: Bearer <token>. Browser-side code must never receive the
token, must not call the backend directly, and must not implement a generic
arbitrary-path proxy. Authenticate and authorize each visitor/action in the
Site server, use an allowlist of API routes, enforce CSRF protections for
browser session mutations, and limit response sizes, timeouts and rate.
Do not accept a backend URL from a visitor. Treat model messages as untrusted
text, not HTML or instructions. Keep the Site private and test only with
synthetic data; Site editor access can include secrets and storage.

## API contract (v1)

All routes require the bearer token. A disabled API returns 404; missing or
incorrect token returns 401; disallowed order access returns 403.
The API uses existing local validation and transactional store operations.
Responses are no-store. Requests with invalid content or order data are
rejected; stale/repeated review actions and blocked exports return 409.
Every response has a generated X-Request-ID for diagnostics.

| Method | Path | Result |
| --- | --- | --- |
| GET | /api/v1/status | Worker heartbeat, database, last observed provider status, queue, recent safe events |
| GET | /api/v1/flow | Pending receipts, recent batches and observed_at |
| GET | /api/v1/flow/{jid} | Per-batch safe trace, receipts, usage, proposal and decisions |
| GET | /api/v1/catalog | Product SKU/name/unit/aliases |
| GET | /api/v1/orders?offset=0 | Up to 100 records in items and has_next |
| GET | /api/v1/reviews | Up to 100 pending review IDs with attempts and creation time |
| GET | /api/v1/reviews/{jid} | Original messages, issues, current order, proposed order and review options |
| POST | /api/v1/reviews/{jid}/resolve | Apply, new, ignore, cancel or reprocess |
| POST | /api/v1/orders/{oid}/close | Close an open order with no unresolved messages |
| GET | /api/v1/export?delivery=YYYY-MM-DD | Configured XLSX/JSON snapshot; optional date |

For apply/new submit Content-Type: application/json with this structure:

~~~json
{"action":"apply","revision":0,"order":{"lines":[{"sku":"P002","quantity":"2","unit":"kg"}],"delivery_date":null}}
~~~

The review detail includes `review_options` (null for ordinary reviews).
When the scope is ambiguous and there is a previous order, it contains
`apply` and `new`, each an Order snapshot or null if no supported draft
could be constructed. The `proposed` field retains the apply draft for
compatibility with the flow display and older read-only clients. The two
snapshots are computed in Python from the same extraction, not by the frontend.
The apply draft includes existing lines and applicable changes; the new draft
starts from an empty order and does not inherit the previous delivery date.

Present both scopes as explicit choices. On selection load the corresponding
snapshot for editing; if null, use the current order for apply or an empty
order for new, with a manual-review notice. Confirm before replacing unsaved
edits. When submitting either action for a review with non-null review_options,
include `"scope":"apply"` or `"scope":"new"` matching the chosen action.
An old client that omits scope receives 409 rather than accidentally applying
the wrong draft. This requirement does not affect ordinary reviews.
Always show validation issues and the previous order; never auto-approve
an ambiguous draft. For an audio message with sequential contrast, its
`messages[]` entry additionally includes `contrast` with
`alternate_text`, `status`, `primary_engine` and `secondary_engine`.
Ordinary text entries retain their original shape. Show the alternate
separately for authorized review only, not as the primary text or as a
verified correction. No media ID or runtime path is exposed.

For ignore/cancel, submit {"action":"ignore","revision":0} or
{"action":"cancel","revision":0}, replacing 0 by the fetched review_revision.
Use {"action":"reprocess","revision":0} with the actual revision only after
explicit operator confirmation (another paid call may be made), for ready or stale reviews. Display
gate.state and earlier_job; blocked reviews must wait for the earlier lot,
stale reviews cannot apply until reprocessed. The backend enforces these
constraints transactionally. See [FLOW.md](FLOW.md) for additive fields.
The server records API actions under the shared actor site. It is not a
per-user audit system; for a multi-user commercial deployment, implement
individual operator identity and audit before enabling write access.
Do not automatically retry writes on timeout. Re-read current state and
ask the operator to reconcile uncertain results.

## Build and verify the hosted panel

Create a new private Site using the supported Sites creation workflow. Use
the API contract above as the integration specification. Build status first,
then read-only screens and finally explicit review/close/export controls.
Use the existing dark operator console (Pedidos, Flujo, Revisiones and Estado)
as the visual reference. See [FLOW.md](FLOW.md) for the full trace contract and
[the Work creation prompt](SITES_PROMPT.md) for a copyable integration brief. Preserve approval; display offline/degraded states distinctly.
Require confirmation on cancel, close and new-order actions. Show stale
state on 409, refresh after mutations, and display the request ID on errors.
Never fabricate live metrics when the backend cannot be reached.

Test GET status through the Site server, unauthorized visitor denial,
negative token tests, all review actions, export and backend-offline behavior.
Do not enable real-data access before checking actual Site hosting region,
privacy agreements, access controls, retention and recovery. No Site is
created, deployed or connected by this repository; this is a portable
integration boundary and the live Site acceptance checklist.

## Connect a synthetic Site to the backend

1. Update the local repository and run the backend with the saved private
   configuration. Generate a separate random SITE_API_TOKEN locally; enable
   SITE_API_ALLOW_ORDERS=1 only on the synthetic demo. Restart the backend.
2. Keep the temporary Cloudflare tunnel running, or use the VPS HTTPS URL.
   Test the public /health endpoint without including any credentials in its URL.
3. In ChatGPT web or desktop, select Work, use @Sites, and paste the creation
   brief in [SITES_PROMPT.md](SITES_PROMPT.md). Give the builder access to the
   private repository or provide the cited source files without secrets.
4. Set MEP_BACKEND_URL and MEP_SITE_API_TOKEN in the Site runtime environment
   or secrets settings, never in generated browser code or the chat prompt.
   Use the base HTTPS address without /webhook or /api/v1. Follow the current
   Site publish flow to apply runtime configuration; confirm a private preview.
5. Test the server-side status call, flow list/detail and a synthetic review.
   Keep the Site private. Confirm the offline warning by stopping the local
   backend and then restarting it. If the temporary tunnel changes, update
   the Site backend URL and the Meta callback separately.

These instructions are an integration checklist, not evidence that a Site has
already been deployed or connected. Actual runtime outbound HTTPS support and
access controls must be verified during Site creation.

## Full-hosted feasibility gate

Before porting everything, validate a private synthetic Site with:
public Meta-compatible GET challenge and signed raw-body POST; durable
deduplication before acknowledging; durable job storage and scheduled
execution with bounded retry and crash recovery; exact provider request
masking; Excel template fidelity; authenticated operator actions; backup and
restore/export; limits, availability and costs. Keep the current Python
implementation working until the new runtime passes the same contracts.
Do not move business secrets or the live Meta callback for an experiment.

## Operator throttling

HTTP 429 includes Retry-After (seconds). Preserve it in the server proxy
response and display a temporary rate-limit state rather than treating it
as a failed order. Back off polling, keeping existing data visible and
marked stale. Never automatically retry a write; refresh state and ask
the operator before resubmitting. The v1 routes, bearer token, review scope
and revision contract are unchanged. Inference budget exhaustion suspends the durable inference queue until the
local budget allows another call; original accepted messages remain queued.

### Persistent inference outage status

The status response adds `queue.inference_pause` (null when no pause is
recorded); GET flow also adds `inference_pause`. A non-null object contains
`category`, `code`, `since`, `last_failure_at`, `next_retry_at` (Unix
seconds), `failures`, `duration_seconds`, `retry_in_seconds` and
`waiting_messages`. Categories are billing, authentication, configuration,
budget, rate_limit, rate_limit_or_quota and unavailable. Display a persistent
warning on status/flow with the reason, waiting count and retry deadline;
keep readiness and last observed provider status separate. When the retry
time elapses, show pending/in progress until a fresh response clears the
pause. Do not infer restored access solely from the clock. Unknown 429 does
not prove exhausted credits. Poll existing GET routes; no new write endpoint
or paid health probe is required. Treat this field as additive and tolerate
its absence on older backends. A Site must update its own UI to render it.
