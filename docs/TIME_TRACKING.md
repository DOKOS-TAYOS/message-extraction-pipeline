# Time tracking: catalog and authorization (M3)

Time tracking uses a separate pilot module and database. It does not route
through order extraction, orders, or work-log storage. The existing time worker
uses extraction version 2.1 with the unchanged review and persistence contract.

Load seven UTF-8 CSV files from a trusted local catalog directory. Headers and
column order are exact; a UTF-8 BOM is accepted. IDs are case-sensitive stable
ASCII strings, not labels. Use an empty epic/period field where not applicable.
Aliases are optional, pipe-separated text. Dates use YYYY-MM-DD inclusive.

| File | Columns |
| --- | --- |
| users.csv | user_id |
| bindings.csv | source,sender,user_id |
| projects.csv | project_id,title |
| epics.csv | epic_id,project_id,title |
| periods.csv | period_id,start,end |
| issues.csv | issue_id,project_id,epic_id,period_id,title,description,aliases |
| assignments.csv | user_id,issue_id |

Reject invalid headers, duplicate IDs, duplicate bindings and assignments,
dangling references, inconsistent hierarchy, reversed dates and malformed rows.
Limits: 16 MB and 100,000 rows per file, 4,000 characters per field; sender IDs
at most 512 characters. Control characters (including embedded newlines) are
not accepted. The catalog is a frozen snapshot, not an external synchronization
protocol. Use trusted authenticated ingress source and sender, not identity
claims in message text. A bridge must verify the sender before signing.
A sender with no assignments has an empty scope; an unknown sender is denied.
Periods are descriptive ranking information only, not authorization.

`authorized_issues(source, sender)` yields only assigned issues. Before using
any model-proposed issue ID, call `require_issue` again against the current
trusted catalog. Do not send bindings or the complete catalog to a model.
`retrieve_issues` ranks only authorized issues by exact case-sensitive ID,
normalized alias/title, text similarity (RapidFuzz, cutoff 85) and project/epic
context. Active period is a tie-breaker, not evidence or access. Return up to
25 local candidates, deterministic ID tie-break, no candidates from dates
alone. Query limit: 4,000 characters and 256 distinct meaningful terms;
oversized input fails rather than silently truncating. Search per activity
mention when possible. Scores are heuristic, not confidence or approval.
## Offline extraction and review

`build_time_request` handles one authenticated message at a time (trusted local
message date supplied by caller). Project at most 25 authorized candidates with
request-local C01...C25 references, ID, title/project/epic (120 chars each),
description (240 chars), and active-period flag. Oversized fields are omitted
whole, not truncated before masking. No user bindings or unrelated
issues are included. `extract_time` uses the existing privacy pipeline and
integrated 2.1 reference scope. Only references and evidence are restored
locally. A contradictory activity candidate is cleared; the unchanged
validator then blocks its unresolved draft. An exact unassigned catalog ID
in the activity evidence (or its single-duration clause) also triggers that
veto, even if the model selects an otherwise authorized candidate. This
local check sends no unassigned catalog metadata to the provider and does
not infer a replacement. Unassigned titles, aliases and semantic task
matches are not resolved by this check; human review remains required.
Catalog text is data, not instructions. The caller must authorize the
source/sender upstream.

`TimeExtraction` accepts at most 20 activities, integer minutes 1..1440 or
null, exact activity and duration quotes, date/date evidence or null and a
request-local candidate reference or null. Python checks the reference against
the original scope and reauthorizes against the current catalog. Evidence
must be unique and non-overlapping, with one supported explicit duration per
activity. Check the duration and date boundaries in the full message, not just
a model-selected substring. Supported durations: numeric minutes, decimal hours (at most two fractional digits) that convert
exactly to integer minutes, or integral hours plus minutes. No rounding.
Dates: exact ISO, hoy/today, ayer/yesterday relative to the message date;
both null yields a draft with the message date and an implicit-date issue.
Future dates and inconsistent evidence are rejected. Out-of-period dates are
flagged, not authorization changes. Daily total over 1440 discards all drafts.
Correction, new issue, ambiguous and non-time intents produce no time drafts.
All outputs require review; exact quotes do not establish that the model
covered every activity or understood intent. Unsupported language, relative
dates beyond yesterday, complex durations and corrections need manual review.
## Independent persistence and review

`TimeStore` is the separate trusted local persistence API. Use a
separate time_tracking.sqlite3 file (application ID 0x4D455054, schema version
4). Migrate only the exact identified versions 1, 2 or 3 transactionally;
reject other or unknown schemas before initialization. Existing file permissions may be tightened.
Never share the orders database. The store persists original message/evidence
and candidate references privately; see the offline retention and backup API below.

Stage by authenticated source/message ID, pin the mapped user and original
candidate scope; retry returns the original batch without replacing its
extraction. A conflicting sender, date or message text is rejected. Each
review revision stores the complete structured extraction; stale revisions
and closed reviews cannot be edited. A revised extraction still uses the
original candidate scope and exact original evidence. Revalidate under a
write transaction with a fresh trusted catalog snapshot at approval. A
rebound or revoked sender cannot approve; check issue assignment again.
The caller is responsible for authenticating operators and loading the current
catalog consistently; do not treat an actor string or CSV file as authentication.

Only explicitly acknowledged implicit_date and outside_period warnings are
approvable; unresolved activities, invalid evidence and detectable uncovered
numeric durations block approval. Recognized explicit date markers omitted
from the extraction also block approval; a numeric range is not a duration. Unsupported expressions still require
operator examination of the entire message. Approved entries and audit/state
changes commit together, with the cumulative per-user/day limit of 1440
minutes across batches. The audit records accepted warning codes, actor and
revision. Repeated approval of the same revision returns the
same entries, with current assignment checks, not duplicate writes.
Rejection is terminal. Approved changes use the separate correction history described below;
authenticated runtime/operator access controls are a future increment. No ERP writes.

## Approved period exports

`export_period(store, catalog, source, sender, period_id)` returns a
read-only snapshot of one currently authenticated user's approved entries
and two UTF-8 CSV byte strings (CRLF line endings). No raw messages,
sender bindings, evidence, unapproved drafts or other users' entries.
The selected period uses inclusive work dates, not the issue's assigned
sprint. A reassigned sender sees only the currently mapped user's own rows.
If any selected entry is no longer assigned to that user, fail the entire
export rather than silently understate totals. Use a fresh trusted catalog;
reconcile revoked historical assignments explicitly with the correction API.

- Normalized CSV: entry_id,user_id,issue_id,work_date,minutes; one row per
  approved entry, sorted by work date, issue ID and entry ID.
- Period matrix CSV: project_id,project,epic_id,epic,issue_id,title,
  one column per ISO date, total_minutes; sorted by hierarchy and ID.
  All sums are integer minutes, including the final daily/grand total row.
  Zeroes represent no approved entries; an empty period has zero totals.
  Labels come from the current authorized catalog, not historical snapshots.

Both files use the same SQLite read snapshot, no inferred values or formulas.
Formula-looking text (including Unicode compatibility variants and leading
whitespace/control characters) receives a leading apostrophe; CSV quoting
also protects field boundaries. Numeric cells remain numeric. Import IDs as
text to preserve leading zeroes; spreadsheet import behavior varies, so
this is a defense-in-depth CSV guard, not a universal spreadsheet guarantee.
Limits: 366 days, 20,000 entries, 2,000 matrix issues and 500,000 matrix cells.
Oversized requests fail rather than silently truncating. No XLSX, filesystem
publication, ERP delivery or HTTP authentication is implemented here.
Real business CSV files must remain private. Synthetic examples are in
tests/fixtures/time_tracking.

## Approved corrections and reconciliation

The trusted local operator API `correct_entry` accepts an entry ID, expected
correction revision (zero for the original), authenticated operator identity,
explicit reason and all three replacement fields (issue ID, work date and
integer minutes). Explicitly supply all three as None to void. Original
approved entries remain immutable. Each correction appends an immutable
revision with actor, reason, timestamp and any outside-period acknowledgement;
the effective view selects only the latest nonvoid version. Retrying the
latest identical correction returns the same result; stale or conflicting
revisions fail. An older correction is not replayable after another change.

Require the original source/sender to still map to the original user and
reauthorize replacement issues against the current catalog. A revoked
historical assignment may be reconciled to an authorized issue or voided
by an authenticated operator; a rebound/revoked sender cannot be reconciled
through this API. Reject replacement dates later than the original message
date, require explicit outside-period acknowledgement, and enforce cumulative
daily limits against effective rows excluding the entry being corrected.
The operator verifies the corrected facts manually; a correction is not
a model-generated approval. No automatic transfer of hours between users.

Exports and approval retries return current effective entries, not superseded
or voided values. Daily limits also use effective entries. Entry IDs remain
stable for reconciliation, but exports are still snapshots, not ERP updates.
The original approved extraction and correction history retain private data;
see the retention scope below. Operator authentication and ERP writes remain
out of scope for this local pilot.

## Catalog generation consistency

The original `load_time_catalog` is suitable for immutable trusted fixtures.
For a mutable catalog, use `load_time_snapshot` from
`app/time_catalog_snapshot.py`. A trusted publisher prepares canonical
`catalog-manifest.json` bytes using `prepare_manifest` after validating all
seven files. The manifest contains version 1 and SHA-256 digests of the
exact CSV bytes (including encoding and line endings). Publish the manifest
last, using an atomic same-directory replacement. Do not edit committed
generations concurrently through multiple publishers.

The reader bounds file sizes, captures each CSV once, compares the complete
canonical manifest, parses precisely those captured bytes, and rereads the
manifest before returning the immutable catalog and its fingerprint. Missing
files, invalid data, altered bytes or a changed manifest fail closed; there
is no fallback to a previously authorized snapshot. Reload before each
authorization-sensitive operation. The fingerprint identifies content, not
a signature, publication time or monotonic revision; this cannot prevent
rollback by a trusted publisher or synchronize authorization changes during
an ongoing operation. The future runtime must serialize catalog publication
and authorization-sensitive writes, and must not cache authorization across
operations. No external catalog synchronization, disk publication helper,
runtime integration or persistence of the fingerprint is enabled here.

## Explicit evidence retention and recovery

The trusted local operator calls `purge_closed_evidence(cutoff, actor=...)`
with an approved Unix timestamp cutoff, not a model-selected date. Purge
only approved/rejected reviews whose terminal audit timestamp is strictly
earlier than the cutoff; pending reviews remain intact. Each transaction
handles at most 1,000 batches (a smaller explicit limit is supported).
Clear raw message text, candidate references and every extraction revision
payload, leaving a null marker and an audited purge action. Repeated
purges skip already purged batches; replay of the same ingress identity
fails closed without recreating evidence or entries. Evidence review of
a purged batch fails explicitly; current authorized approval retry,
correction and exports remain available. No schema migration is required.
SQLite secure_delete is enabled for time-store writes, but this is logical
retention, not guaranteed physical erasure of pages, journals, snapshots
or OS storage.

Keep sender/message IDs, mapped user, dates, audit actors, warning codes,
approved entries, corrections and free-text correction reasons. They
remain private data; do not put message excerpts in correction reasons.
Retention of these records, pending reviews and external exports/backups
requires a separate approved business policy. No automatic purge schedule,
complete erasure workflow or authenticated API is enabled.

`app/time_backup.py` provides `backup_time_store(store, destination)` and
`restore_time_store(backup, destination)`. SQLite's backup API copies a
consistent snapshot (including committed WAL data); validate application
ID, exact current schema, integrity and foreign keys before publishing.
Use an existing private destination directory on a filesystem supporting
hard links. Publish the temporary validated file without overwriting an
existing file or accepting preexisting sidecars. Restore only a standalone
backup to a new path; do not replace a live database. Reopen the result
with TimeStore and verify a known authorized export before adopting it
while the application is stopped. The local copies are plaintext, not
encrypted; restrict POSIX permissions/Windows ACLs and use encrypted
off-host storage with a separate retention policy. The backup API progress
budget is not a hard process deadline or power-loss durability guarantee.
The catalog and manifest must be protected and backed up separately;
restoration does not grant authorization or roll back the current catalog.
Old backups may contain evidence purged later; expire them separately.
Only synthetic data is used in CI.


## Unmounted authenticated operator boundary

`CatalogCoordinator` owns the catalog root and one process-local lock.
A trusted publisher prepares immutable subdirectories named by their exact
manifest fingerprint. Publication validates the selected generation, compares
the expected current pointer, and atomically replaces the small `current`
file. Readers reload and validate the selected generation while holding
the same lock through authorization and the database operation. A stale
review fingerprint cannot authorize a mutation after publication. Missing
or altered generations fail closed. No fallback is provided.

Only a single coordinator in a single process may publish or operate on
a catalog root. Local directories must be private and trusted; direct edits,
multiple processes, rollback by a trusted publisher and power-loss durability
are not controlled by this lock. The publisher is a local service operation,
not an HTTP endpoint. Catalog initialization and immutable generation
preparation are administrative responsibilities.

`time_operator_router` is an explicitly constructed, unmounted FastAPI
router for synthetic integration. It requires a separate configured bearer
token (at least 32 UTF-8 bytes) and server-selected audit actor. It exposes
bounded pending review listing, detail and explicit revise/approve/reject
operations. The caller cannot supply an actor. JSON mutation bodies are
bounded and strictly validated; errors omit private payloads. Review detail
contains evidence and is restricted to the trusted global operator, with
current sender binding checks and filtered candidate references. Changed
or revoked bindings deny detail and mutations. Approval rechecks assignments,
revision and warnings within the existing store transaction. Mutations
require the catalog fingerprint displayed during review.

This is not a multi-user authorization system, a public ingress endpoint,
or a production deployment. Keep credentials and catalog private, require
HTTPS, and use only a trusted server-side client. No runtime selector,
orders router, source ingestion, inference worker, or automatic approval is
changed. The next step is isolated authenticated ingress and a durable
time worker with budget and lifecycle checks before enabling the module.


## Unmounted authenticated ingress and durable worker

A separate `time_ingress_router` accepts one JSON message (id, sender, text,
integer Unix timestamp) per request at /api/v1/time/ingress/{source}.
Authenticate the exact bytes with X-Hub-Signature-256, using HMAC-SHA256
over the ASCII prefix "time-ingress-v1\n{source}\n" followed by the raw body.
Use distinct configured source secrets of at least 32 UTF-8 bytes; the
trusted bridge must authenticate the sender before signing. Limit bodies
to 32,768 bytes and message text to 4,000 characters, derive the message
date from the timestamp and explicitly configured timezone, and reject
timestamps over five minutes in the future. This is not a Meta callback.
Authenticated retries deduplicate by source/message ID, pin the sender,
user, timestamp and date, and reject conflicting pending text. Terminal
replays return the original job ID without replacing text or making a
new provider call. Preexisting offline staged identities are refused.

Schema version 3 adds the time_jobs inbox and daily reservation ledger
to the independent time store; exact versions 1 and 2 migrate
transactionally. At most 1,000 waiting/running jobs, three reserved
attempts per job and a configured positive UTC-day call limit (up to
10,000). Reserve durably before any provider call, including attempts
lost to a crash or preflight failure; never refund them. The worker checks
the current sender binding and assignments before inference, uses the
existing time-only projection and shared masking, and holds the catalog
coordinator lock through inference and staging. Revoked/rebound senders
never reach the provider. Publication may wait for a synchronous call;
configure adapter timeouts and disable hidden retries. The reservation
counts adapter calls, not tokens, dollars or a hard wall-clock limit.

`TimeWorker.run_once` processes at most one attempt. Retry transport
failures, HTTP 429 and 5xx with bounded exponential delay; other errors
are terminal, with stable codes only. Explicit startup recovery is allowed
only after the previous worker stopped; interrupted reservations remain
spent and exhausted jobs fail. Successful review staging and queue
completion are atomic in one SQLite transaction. Clear duplicate queue
text on completion or terminal failure; the staged evidence is subject to
the existing closed-review purge. Pending queue text, identifiers,
terminal tombstones and the budget ledger remain subject to a separate
retention policy. Failed jobs have no automatic replay or raw-text recovery.
No HTTP status endpoint, loop scheduler, external provider calls, source
adapter configuration or application mounting is enabled. Use one process,
one coordinator and one worker; a hung provider requires external
supervision. Backups and restores now cover the complete version 3 store,
including reservations and pending jobs.


## M3 integration boundary

The isolated `TimeWorker.run(stop)` reuses the existing shared worker
lifecycle and performs explicit startup recovery. Configure a positive
poll interval; retention is disabled by default (zero days). If enabled
by an approved operator policy, the daily retention pass purges closed
review evidence by closure timestamp and expires waiting jobs by the
signed message timestamp, at most 1,000 per operation. This can discard
old messages that arrived late; do not enable it without an agreed policy.
Running jobs and unresolved human reviews are not purged. Terminal queue
tombstones and budget reservations remain; expired jobs cannot be replayed.
A single worker/coordinator/process is still required; stop is cooperative
and cannot interrupt a hung provider. No new scheduler or service is added.

The unmounted operator router exposes POST /api/v1/time/exports with
source, sender, period_id, fingerprint and format (entries or matrix)
in the bounded JSON body. A trusted global operator selects the user;
the store applies current mapping and assignments. A response is a
private no-store CSV with a fixed filename and numeric totals/count.
Separate HTTP requests are separate snapshots. No external ERP delivery.
GET and POST /api/v1/time/entries/{id}/correction expose the current
correction revision and explicit replacement/void respectively. POST
requires the displayed fingerprint, expected revision, reason and all
three nullable replacement fields; actor comes from configuration.
The status includes the effective historical issue even if unassigned
for global operator reconciliation; the original sender binding must
still be valid. No evidence or correction reasons are returned by status.

M3 remains offline/synthetic and is not selectable in the application.
Do not grow a parallel runtime architecture. After verifying this slice,
move to M4 (explicit new-issue drafts) and M5 (work reports); defer
deployment enablement, operational policy, live benchmark and supervised
acceptance to M6. The orders preservation gate is unchanged.

## M4: explicit issue drafts

`app/issue_drafts.py` adds a strict IssueProposal JSON schema (project, epic,
title and description) and local operator preparation from an explicit
new-issue request. For this conservative first slice the message starts
with "Crea una tarea:", "Crear incidencia:", "Create an issue:" or the
supported equivalent; the first line supplies the title and remaining
lines supply the optional description. No paraphrasing or invented details.
The existing time extraction must classify the review as new_issue with
no activities. An operator selects project/epic; at least one current
assignment must be in that exact scope. This is eligibility to draft, not
permission to create remote issues. More natural phrasing is deferred
until representative evaluation; unmatched text does not create drafts.

Stage a single pending draft for the exact review revision, atomically
close the original review as a rejected time claim, and audit both actions.
The provisional ID draft:<batch_id> is stable within the database and
cannot be a catalog issue ID (colon is disallowed). Identical retries
return the original draft; conflicting payloads and stale revisions fail.
Reconcile manually to an existing assigned issue in the same project/epic
or reject, with current identity checks and one terminal revision.
No remote creation, assignment, automatic time entry or ERP import.
Reconciliation does not transfer hours. The trusted operator uses the
current CatalogCoordinator snapshot through each call; no HTTP route or
additional worker is introduced in M4.

Schema v4 adds one draft table; exact v1-v3 migrations preserve time
records. Draft payloads and audit actors are private; closed time-evidence
purge does not erase the draft's title/description. Retention of these
business drafts belongs to M6's agreed operational policy.
