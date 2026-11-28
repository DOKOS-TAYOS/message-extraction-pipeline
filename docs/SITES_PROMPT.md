# Copyable Work / Sites brief

Create a private interactive website in ChatGPT Sites (@Sites) named
Message Extraction Pipeline. It is the hosted operator frontend of an
existing Python backend, not a replacement backend.

Use the private GitHub repository DOKOS-TAYOS/message-extraction-pipeline
(main), especially docs/SITES.md, docs/FLOW.md, app/operator_api.py,
app/flow.py, app/templates/flow.html, app/templates/base.html and
app/static/panel.css. If access is unavailable, ask me for these exact files
without secrets. Read the API contract before implementing. Do not change
the Python repository, Meta callback, database, provider or existing order
validation.

Design a responsive Spanish operator console with a dark default theme,
optional light theme, readable tables, clear status indicators and restrained
visual hierarchy. Use four tabs: Pedidos, Flujo, Revisiones, Estado.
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
documented endpoints. Do not duplicate extraction or persistence, relax
validation or automatically retry uncertain writes; refresh on HTTP 409,
explain conflicts and show X-Request-ID for errors. Do not publish publicly.

Prefer the simplest supported Sites runtime, minimal dependencies and
maintainable code. Test unauthorized access, no secret leakage, status/flow
from the real backend after I configure the two runtime values, offline
behavior and a synthetic review/export. Distinguish tested from untested
features. Deliver a private preview and precise instructions to configure
secrets, publish privately and change the backend URL later.
