# Live flow and privacy-safe trace

The built-in operator panel has a dark default theme, light-theme toggle,
responsive tables, and a Flow tab (/flow). The theme preference is the only
value stored in browser local storage. Flow and Status refresh every 2.5 seconds
while visible, unless paused or focused inside the changing region. Refresh
failures keep previous data visible and label it stale. No external JavaScript,
fonts, charting libraries or WebSocket infrastructure is required.

## What the trace shows

Receipts and decisions are derived from existing durable records. Pending
messages are shown before grouping; select a batch ID once the worker claims
it. Each processing attempt has its own observed events.

| Phase | Meaning |
| --- | --- |
| claimed | Worker acquired a job |
| batch_prepared | Messages and local context were prepared |
| masked | Actual request instructions and data were pseudonymized |
| model_started | About to invoke provider adapter; not a network acknowledgement |
| model_returned | Adapter returned a parsed structured response and usage |
| schema_checked | Local task schema validation succeeded |
| locally_processed | Authorized local restoration of evidence completed |
| extracted | Intent, operation-action counts and ambiguity count |
| validation_started / validation_finished | Local deterministic validation and issue count |
| fallback_selected | Alternate proposal chosen, still subject to existing review safeguards |
| model_skipped | Demo or oversized batch; no model invocation |
| stored | Processing result committed to SQLite |
| failed | Safe failure code and broad stage; retry/review follows existing policy |

A model attempt has role primary or fallback. Failed attempts may have only a
prefix of the stages. Do not present a future stage as complete. Receipts carry
both source time and local reception time; other events use UTC wall-clock
timestamps. Durations in stage data use monotonic time. No inference internals,
reasoning chain, raw HTTP bodies or unobserved network timings are captured.

The masked event reports distinct generated pseudonyms by type across the
actual request (including context and instructions), not number of occurrences.
Example: EMAIL x 1 means one distinct email pseudonym was created. It does not
disclose the original, the mapping or token itself. The system does not store
a second copy of the input or masked payload for visualization. Authorized
operators can inspect original messages in existing pending reviews. The
proposed order is the currently stored proposal, or the saved snapshot after
application; it is not necessarily the exact raw model output. Pseudonymization
is best-effort pattern masking, not a guarantee that all personal data is absent.

## API contract shared with Sites

Both endpoints require the optional server-side bearer token and
SITE_API_ALLOW_ORDERS=1. Existing UI authentication stays independent.

- GET /api/v1/flow returns observed_at (Unix seconds), pending (total ungrouped),
  pending_receipts (up to 30 objects with ts and received) and jobs (up to 100
  recent records with id, state, attempts, created, finished, message_count,
  first_received). Counts based on this recent list are not global totals.
- GET /api/v1/flow/{jid} returns id, state, attempts, created, finished,
  observed_at, proposed (Order or null), receipts (ts, received), events
  (attempt, phase, ts, data), usage (model, input_tokens, output_tokens, ts)
  and decisions (action, order_id, ts). All times are Unix seconds.
  An unknown job returns 404; an empty events array is a valid historical case.
- Event data is phase-specific. Common role is primary/fallback. masked includes
  unique_pseudonyms, kinds (object of category counts), milliseconds.
  model_returned includes seconds, input_tokens, output_tokens. extracted
  includes intent, actions (object of action counts), ambiguities.
  validation_finished includes issues (count), has_proposal (boolean).
  stored includes state and optionally issues. failed includes code and stage.
  batch_prepared includes messages. model_skipped includes reason.
  Unknown fields/phases should be rendered defensively as text, not HTML.

Trace metadata is stored in a new SQLite table created automatically; at most
the most recent 4000 events are retained globally. Existing jobs are not
backfilled with invented stages. Partial traces are possible after eviction,
process crash or storage errors. The current job state and decisions remain
authoritative. Trace storage is best effort and storage errors are logged
without exposing payloads. Backups include this metadata. It contains order
metadata and must remain private. Real-data retention and sharing require
review of the business privacy policy.

## Verify locally

Run the existing test suite, then start with python -m scripts.run.
Open /flow, send a synthetic message containing a synthetic email and product,
select its batch, watch actual states and inspect the masked stage. Confirm
the final proposal in Revisiones and the saved decision in Flujo. Test a
restart, light theme, mobile layout and disconnected-state behavior. Offline
demo does not make a model request, so it intentionally shows model_skipped.
See [OPERATIONS.md](OPERATIONS.md) for readiness and failure diagnosis and
[SITES.md](SITES.md) for the hosted frontend contract.
