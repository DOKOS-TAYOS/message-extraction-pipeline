# Copyable Work / Sites brief

Update the existing private ChatGPT Site (@Sites) named Message Extraction
Pipeline in place. Keep its working server-side connection and secrets,
visitor access controls and private visibility. It is the hosted operator
frontend of the existing Python backend, not a replacement backend. If
no existing Site is accessible, report that limitation before creating a
duplicate.

Use the public GitHub repository DOKOS-TAYOS/message-extraction-pipeline
(main), especially docs/SITES.md, docs/FLOW.md, app/operator_api.py,
app/flow.py, app/templates/flow.html, app/templates/base.html and
app/static/panel.css. If access is unavailable, ask me for these exact files
without secrets. Read the API contract before implementing. Do not change
the Python repository, Meta callback, database, provider or existing order
validation.

Redesign the responsive Spanish operator console to match the supplied
reference screenshot and the updated local panel: dark navy background,
collapsible icon sidebar (Pedidos, Flujo, Revisiones, Estado), compact top
bar, search, five KPI cards, connected stage tiles in a horizontal row on
wide screens, batch table on the left and selected-batch detail/events on
the right. Use concise labels, hover hints and accessible click/focus
disclosures, not large paragraphs. Offer optional light theme. Use colors
for actual states only, with text labels. Read metrics, stages and gate
directly from the updated API; do not estimate confidence or progress.
The Flujo tab is the centerpiece: show pending receipts, the latest batches,
selection of a batch and a chronological observed timeline from reception to
grouping, masking, provider invocation/response, local processing, validation,
review and saved decision. Show retry attempts separately, actual elapsed time
and token usage, distinct masking counts by category, intent and action counts,
and the structured proposal/saved snapshot. Do not invent a completed stage,
PII value, raw model output, token use or timing. Show missing historical
traces, skipped model calls, partial traces and failed attempts explicitly.

Use the existing API only. Set two server-side runtime configuration keys:
MEP_BACKEND_URL (HTTPS base URL) and MEP_SITE_API_TOKEN (secret). Never put
the token in browser code, local storage, logs, prompts or a public setting.
Use a fixed allowlist of backend endpoints and server-side Authorization:
Bearer token; do not create an arbitrary URL proxy. Verify supported server-side
HTTPS access before claiming integration. Require authenticated authorized
visitors on the Site server, enforce CSRF for writes, timeouts, limits and
no-store. Render all returned text safely, not as HTML. Keep the Site private;
use only synthetic demo data and never ask for my Meta or OpenAI credentials.

Implement status and read-only flow first. Poll while visible about every
2.5 seconds, allow pause and manual refresh, preserve selection and indicate
stale/offline state. Do not show mock data as live. Then implement explicit
operator review/approval, cancellation, closing and export through the
documented endpoints. Show multiple simultaneous reviews for the same contact; the backend
groups by receipt time and supplies the actual debounce_seconds. Display
provisional context_job, gate.state and earlier_job. Block approval of
blocked/stale reviews, expose explicit reprocess for ready or stale reviews after
confirmation of another inference/cost, and send the current review_revision
as revision on every resolve request. Never invent or override these gates.
Make review navigation one-click: the pending-review KPI links to the inbox,
each review-state batch has a direct Revisar action, and the entire review
card is an accessible link. Design the review workspace with original message
bubbles, validation issues, prior context on one side and the editable order
on the other. Show previous quantities for the selected SKU, explicit date,
add/remove product controls, and distinguish absent model proposals from
actual proposals. If review_options is non-null, offer explicit apply/new
scope selection and load the corresponding backend snapshot, not a
frontend-computed merge. If a draft is null, permit manual editing with
the appropriate starting context. Protect unsaved edits when switching
scope; submit the matching scope field with the selected action and
review_revision. Never use the apply draft for an independent new order.
Use Guardar y siguiente to save once then open the first
non-blocked review (never auto-approve the next). Confirm ignore, cancel,
new-order and reprocess actions. Keep unsaved review edits out of polling.
Use the existing API and preserve all gate and revision checks.
Do not duplicate extraction or persistence, relax
validation or automatically retry uncertain writes; refresh on HTTP 409,
explain conflicts and show X-Request-ID for errors. Preserve Retry-After
on HTTP 429; pause polling until the indicated delay, display the existing
data as stale, and never retry writes automatically. Show budget-related
manual review reasons and skipped model stages using backend data.
Do not publish publicly.

Prefer the simplest supported Sites runtime, minimal dependencies and
maintainable code. Test unauthorized access, no secret leakage, status/flow
from the real backend after I configure the two runtime values, offline
behavior, two spaced batches from the same contact, blocked/stale review
handling, explicit reprocessing and a synthetic review/export. Distinguish tested from untested
features. Deliver a private preview and precise instructions to configure
secrets, publish privately and change the backend URL later.
