# Live flow and privacy-safe trace

The built-in operator panel has a dark default theme, light-theme toggle,
responsive tables, and a Flow tab (/flow). Only theme and sidebar preferences are stored in browser local storage. Flow and Status refresh every 2.5 seconds
while visible, unless paused or focused inside the changing region. Refresh
failures keep previous data visible and label it stale. No external JavaScript,
fonts, charting libraries or WebSocket infrastructure is required.

## Dashboard

The collapsible sidebar preserves the four operator areas. The Flow view
provides global active jobs (queued/processing), messages in processing and
pending reviews, plus mean observed model duration and failed events over the
last 24 hours of retained traces. These last two are not complete lifetime
metrics. No confidence or percent-complete estimate is invented. Filter the
latest 100 batches by ID, state or last phase; expand stage cards and event
details as needed. Without explicit selection, the newest batch is shown.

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
| model_skipped | Demo, oversized batch or exhausted inference budget; no model invocation |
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
  validation_finished includes issues (count), has_proposal (boolean), and issue_codes (fixed codes, not issue text; applies to that validation pass).
  stored includes state and optionally issues. failed includes code and stage.
  batch_prepared includes messages. model_skipped includes reason (demo,
  batch_limit or budget).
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

## Receipt-time grouping and dependent reviews

The default DEBOUNCE_SECONDS is 5 and MAX_WAIT_SECONDS is 60. Existing .env
and shell overrides retain their values; edit them deliberately. The worker
selects the earliest contiguous group for each source-scoped contact, in
backend receipt-time order. A gap greater than or equal to the debounce,
a span reaching the maximum wait, or the message limit ends the group.
A positive window waits for inactivity unless the group boundary, maximum
wait or size limit is already reached. Zero debounce groups the available
prefix immediately (bounded by the other limits); zero maximum wait
disables the time-span split and permits immediate claiming. Source timestamps
are still used for chronological interpretation and late-message checks.
The worker remains sequential; a pending retry can delay later inference for
that same contact, but a pending review cannot.

At claim, the worker captures the current approved order or, if available,
the latest earlier pending proposal as provisional context. If the preceding
review has no proposal, it captures the approved order but still records the
dependency. No unapproved proposal becomes an applied order automatically.
Review actions are serialized in receipt/batch order for each contact.
When the preceding review is applied unchanged and the open order equals
the captured provisional snapshot, the next review becomes eligible. If the
predecessor was ignored or the snapshot differs, the review is stale.
An operator may explicitly reprocess it (another inference, with possible
API cost) or ignore it after earlier batches are resolved. Reprocessing
retains messages, increments review_revision, clears the old proposal and
captures fresh context at the next claim. It never auto-applies. A retry
preserves captured context and cumulative attempt count. Legacy jobs retain
the prior base version guard; no historical snapshot is fabricated.
For an ambiguous scope with an existing order, the apply draft is the
provisional snapshot when available. Selecting the independent new-order
draft may invalidate dependent reviews if their captured snapshot differs.

The jobs table gains additive columns base_snapshot, context_job,
review_revision and review_options. The last stores conditional review drafts
and is cleared on resolution or reprocessing. Back up SQLite before upgrading;
existing data is preserved.
Do not run an older application against a database with pending dependent
reviews. Close and export still refuse unresolved work.

New additive API fields:

- flow list: debounce_seconds; metrics.active_jobs, processing_messages,
  review_jobs, recent_failures, mean_model_seconds (null if unavailable);
  jobs[].latest_phase and last_event (nullable).
- flow detail: context_job (nullable), gate (null outside review or object
  with state ready/blocked/stale and earlier_job nullable), stages (ordered
  keys receipt, batch, privacy, model, response, local, validation, review,
  result; each has status done/active/pending/skipped/unknown/error and
  nullable ts). These summarize the latest attempt, with retained events
  available for all attempts; fallback observations are separated by role.
  Decisions add manual (boolean). Do not infer timestamps for missing events.
- review list/detail: context_job, gate, review_revision. Pass the fetched
  review_revision as revision in every resolve request. For legacy clients
  omission is accepted only before a reprocessing revision exists.
- Review detail also includes nullable review_options (apply/new snapshots),
  which require an explicit matching scope on apply/new submissions. See SITES.md.
- Resolve supports action reprocess with no order and the current revision.
  A blocked or stale apply/new/cancel is rejected with 409. Refresh the
  review and do not automatically retry writes. Ignore remains possible for
  a stale review once all earlier work is resolved.
