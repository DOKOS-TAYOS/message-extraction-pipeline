# Development checkpoint

Tracking issue: [#37](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/issues/37).
Development PR: [#38](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/pull/38).
Baseline: `086cae965575cdb34e6ea7d5ca09d58cce180a61` on main.

## Evidence at the baseline

- GitHub Actions push runs: Tests 49120123619 and Dependency and image
  security 49120123615 both succeeded.
- Existing text-order evaluation in docs/EVALUATION.md records the 75-case
  holdout on f693dba0847bbb481a24e213b9ef58634e80334a: Qwen3.5-4B 64/75 exact,
  GPT-6 Luna 61/75 exact; zero observed unsafe-without-review and five
  missed mandatory-review labels each. Not evidence of new-domain quality.

## Increment 1: reusable task context

Commit `5273d158fd6e2dd462f5eed830798f6102834296`. Extracted message/timezone preparation, trusted
instruction composition and prompt versioning into app/task_context.py.
The order-facing compatibility facade, public signatures and prompt
text remain unchanged. Tests 49128315127 and Dependency and image
security 49128315129 and Windows installer 49128315116 all passed on
that exact head. Do not apply these results to a later head.

## Increment 2: worker lifecycle and inbox selection

Extract the worker recovery/retention/polling loop into app/worker_runtime.py,
with an explicit processing callback and a small storage protocol.
Extract SQL batch selection into app/inbox.py, using the caller's existing
transaction. Keep Store._next_batch and run_worker as compatible entry
points. Do not change SQL predicates, ordering, job capture, claims, order
processing, provider configuration, storage schema or review semantics.
Add isolated synthetic tests for debounce, maximum batch span and size,
retry isolation, nonblocking review, recovery, retention and stop handling.
Five focused tests passed on Python 3.13.5 in isolation using exact Git
blobs of both new modules, their tests and the existing observability
module. Current-head CI is the integration gate; no new model calls or
dependencies.

## Increment 3: inference accounting and recovery

Separate budget reservation, token-counter validation and recording, durable
provider deferral and pause status into app/inference_store.py. The existing
Store methods remain the transaction owners; the shared SQL functions accept
their connection and never commit independently. Keep the UTC budget windows,
limits, retry delays, stale-claim guard, pause categories and stored schema.
Add synthetic SQLite tests for day/month rollover, limits, usage validation,
deferral, rollback on a failed pause write and pause clearing. No order
table is needed by these tests.

On the second increment (0df87f6292d4b8f3b6462abf74289a88504f5340), Tests
49129317728 and Dependency and image security 49129317744 passed.
Windows installer 49129317702 also passed on that exact head.
Eleven focused tests passed on Python 3.13.5 using exact Git blobs of the
new module, tests and existing app/recovery.py. Full CI is still required
on the new head before integration.

## Increment 4: claim and order context

The queue claim is now in app/inbox.py and calls explicit context capture
and recapture callbacks within the existing Store write transaction.
app/order_context.py owns order snapshots, previous proposals, context
decoding and review gates. Preserve the existing Store entry points,
SQL schema, job ordering, attempts and manual review rules.
Synthetic tests exercise claim, retry, pause and rollback without order
tables; Store integration tests exercise dependent reviews, stale proposals
and explicit reprocessing. The three new isolated claim tests and the
previous fourteen inbox/inference tests passed (17/17, Python 3.13.5,
0.14 s). The new inbox and claim tests match the exact remote Git blobs.
Both Store integration tests and all three CI workflows passed on the
combined head 52cdf704fa716eb84418342853a0d391ae8d33cb: Tests
49130874415, security 49130874405 and Windows installer 49130874445.

## Increment 5: order persistence and resolution

Move order-specific finish, resolve, apply, ignore, close, reprocess, audit
and export rules into app/order_store.py. Store retains the public methods
and owns the transaction; the extracted functions never commit. The order
schema and state transitions are unchanged. Keep audit order_id specific
to orders until a second module proves a shared audit contract.
Add Store regression tests for rollback on audit failure, atomic
close-and-replace and stale review revisions. Full current-head CI and
Ruff must pass before integration.

The fifth increment at cdc78c155da75c2d29ebe1b8190d409739ff1a1b passed
all four platform test jobs, security 49132733731 and Windows installer
49132733760. Tests 49132733756 failed only on Ruff format for the
reprocess signature in app/order_store.py; the logged correction is
included below. Do not count the fifth increment as fully green.

## Increment 6: static module selector and order processing policy

Apply the exact Ruff format correction. Move fallback acceptance and
ambiguous review alternatives into app/order_processing.py; retain the
same provider, stage handling, masking and custom validator behavior.
Introduce a minimal static ModuleSpec in app/module_spec.py with identifier,
database filename and allowed output formats. Accept MEP_MODULE or
[task].module; default to orders, fail closed for unimplemented identifiers
before business file reads or database creation. Preserve legacy database
filename, API and settings. Add synthetic configuration and policy tests.
Only orders is implemented; this is not a generic runtime dispatcher.
Eight isolated checks passed on Python 3.13.5 (0.05 s), using exact Git
blobs of app/module_spec.py and app/pipeline_config.py: default selection,
unsupported identifiers, explicit/legacy TOML and invalid value type.
All five workflows passed on b2ca0c5f433fd9446dd29adbab4c0b04de7d41cf:
Tests 49134807447, security 49134807458, installer 49134807440,
CPU audio 49134807474 and Cohere qualification 49134807443.

## Increment 7: order composition and database identity

Compose the orders catalog, output, Store and existing worker entry point
in app/order_module.py; retain main.load_catalog_and_output and run_worker
as imported entry points and keep the order routes unchanged.
Extend ModuleSpec with a distinct SQLite application ID (0x4D45504F).
Check the ID and schema before initialization, compare legacy column
signatures against the canonical schema and require the five core tables
from the initial open-source version. Allow only known additive tables
and job columns. Mark the database in the same write transaction as
schema creation and migration; set WAL after commit. Require the ID on
subsequent Store transactions. Existing private-file permission handling
is retained. This is not a cryptographic integrity/authentication boundary.
Ten database identity regression cases passed in 0.32 s on Python 3.13.5
using the exact Git blobs of app/db_identity.py, app/module_spec.py and
tests/test_db_identity.py in an isolated harness with the candidate SCHEMA,
Store initialization, transaction, ingest and list_rows methods and existing
private_file implementation. Not a full clone or full-suite result. Full
current-head CI and Ruff remain pending. A rejected file's content is
unchanged by schema validation; existing POSIX permission tightening still
applies before validation.

## Increment 8: legacy fixture correction and M3 catalog

At eb440a01bc84fd58e8c14450901fa98afd7d7322 security 49140386828,
installer 49140386832, CPU audio 49140386816 and Cohere 49140386791
passed. Tests 49140386908 passed Ruff/quality but failed the same
test_old_schema_migration on all four platform jobs. The fixture
had only jobs and nullable counters; the actual initial published
schema (4d47711057e73a07449efb72588eeb9319331a34) had five core tables
and NOT NULL counters. Share its SQL fixture, preserve the old
migration assertions and explicitly reject partial jobs-only databases.
Do not loosen identity validation. This is a deliberate compatibility
boundary: partial synthetic/corrupt schemas are unsupported.

Start M3 offline with app/time_catalog.py, seven CSVs and synthetic
fixtures. Validate identities, hierarchy, periods, assignments and
exact source/sender bindings. Scope issue IDs locally; no inference,
time database or UI is enabled. See TIME_TRACKING.md. Current-head
CI must verify the migration fixture correction and new catalog tests.
Local isolated checks: 28 passed in 0.55 s on Python 3.13.5 (17 catalog
cases and 11 database identity cases). Exact Git blobs verified for the
catalog, catalog tests, identity tests and shared historical SQL fixture.
The identity tests use the previous isolated Store initialization harness;
the complete batching suite and Ruff remain pending in CI.

All five workflows passed on 076b8d31d4b813eb99698e42fd7ef4bf55971475:
Tests 49141743630, security 49141743618, installer 49141743631,
CPU audio 49141743608 and Cohere 49141743628. M2 implementation and
compatibility CI are closed; the additional order preservation gate is
mandatory before merge.

## Increment 9: scoped retrieval and order preservation guard

Add app/time_retrieval.py with bounded local candidate selection after
exact sender authorization. Use exact IDs, normalized aliases/titles,
RapidFuzz text similarity and project/epic context, with period tie-breaks.
No inference, new dependencies or change to existing order production code.
Freeze the nine existing order-critical modules by baseline Git blob ID.
Compare the original llm.py facade from baseline against the current one
using synthetic provider responses and deterministic test-only UUIDs.
This checks preparation, instructions, protected requests, schema, evidence
restoration, usage and deterministic validation for three scenarios.
Full-worker replay and the matched 75-case real-model holdout remain
required before merge. See the updated roadmap.
Thirteen isolated retrieval cases passed in 0.16 s (Python 3.13.5,
RapidFuzz 3.14.3). Exact Git blobs verified for the retrieval implementation,
its tests and existing catalog. Nine frozen production modules and the
baseline facade fixture match their original remote blobs. New facade
comparison tests and full-suite/Ruff validation remain pending in CI.

All five workflows passed on 0ad5c9d7ba3cf4bf3c57dd2ca7bc09eb81d41fc0:
Tests 49142828680 (all four platform jobs and Ruff; Linux Python 3.13
570 passed, 10 skipped), security 49142828721, installer 49142828667,
CPU audio 49142828677 and Cohere 49142828703. The synthetic facade
parity and frozen-source tests passed as part of the full suite.

## Increment 10: offline time extraction and evidence checks

Introduce app/time_task.py with strict schema, separate prompt and bounded
request-local references; use the existing unchanged privacy pipeline.
Introduce app/time_validation.py with exact evidence spans, duration/date
parsing, candidate reauthorization, daily limits and review-only drafts.
One message per request, no time module runtime wiring or persistence.
Use conservative explicit numeric durations and dates; unclear cases remain
review-only. No existing orders production code or dependencies changed.
See TIME_TRACKING.md. Thirty-seven offline cases passed in 0.16 s
(Python 3.13.5, Pydantic 2.13.5, RapidFuzz 3.14.3). Exact Git blobs
verified for both new modules, their tests, the shared pipeline and
catalog/retrieval. The isolated harness uses the provider protocol only
and a reconstructed privacy copy whose exact blob was not verified;
therefore this does not establish full privacy integration. Full CI
and Ruff remain pending. No actual provider requests were made.

## Increment 11: independent time review and approval

At a274f30fd9e3451da863f1dcb8894ebf292e25f9, all four platform test jobs
passed (Linux 3.13: 607 passed, 10 skipped). Tests 49145194375 failed
only Ruff format in time_validation.py and test_time_task.py; apply the
exact logged formatting corrections. The new privacy integration and
orders preservation tests passed in those platform jobs.
Security 49145194324, CPU audio 49145194365 and Cohere 49145194314 passed;
installer 49145194388 also passed before publication.

Add TimeStore with separate SQLite application ID/version, durable
source/message deduplication, user binding pinning, immutable extraction
revisions, explicit review/reject and transactional idempotent approval.
Check current sender binding and assignments; do not approve unresolved
issues or missed detectable numeric durations. Require explicit warning
acknowledgement, cap approved daily minutes across messages, and record
audit atomically. No production orders code or dependency changes.
Persist accepted warning codes in audit. Add conservative tests for omitted
recognized date markers and numeric ranges. The offline store is not an
authenticated operator API; caller must load
a fresh trusted catalog and authenticate the actor. No runtime, retention
or export wiring yet. Local isolated time suite: 85 passed in 0.49 s
(Python 3.13.5), including 55 extraction/persistence cases and 30 catalog/
retrieval cases. Source/test Git blobs, shared pipeline and security
helper verified; local privacy copy and provider protocol harness are not
exact full-repository copies. Current-head full CI and Ruff remain pending.
No paid model calls. No changes to the orders production files.

All four platform jobs and Ruff passed on f5e1e75dfb958086bca87315aa593bc237e89c3c
(Tests 49146147449; Linux Python 3.13: 625 passed, 10 skipped).
Security 49146147470, CPU audio 49146147564 and Cohere 49146147400 passed.
Windows installer 49146147406 passed.
The orders preservation checks remain green.

## Increment 12: approved period exports

Add TimeStore.approved_entries and app/time_export.py for normalized
and period matrix UTF-8 CSVs from one authorized read snapshot. Use
inclusive work dates, integer minutes, stable ordering and totals; no
drafts, other users or raw messages. Recheck current assignments and
deny the whole export if any selected row is unauthorized. Bound rows,
days and matrix cells. Protect formula-like text and preserve numeric
minute cells. No schema change, XLSX or runtime routes.
Twelve new export cases and all 85 prior isolated time cases passed
(97 total in 0.72 s, Python 3.13.5). Verify exact source/test blobs before
publication; this is the same isolated provider/privacy harness, not a
full repository clone or Ruff validation. No changes to orders LLM,
shared production infrastructure or dependencies. See TIME_TRACKING.md.

## Increment 13: approved corrections and reconciliation

On increment 12 head 30b23d26f2bdae6b543a0abbf712fa94e8314aa5,
all four platform test jobs passed (Linux 3.13: 637 passed, 10 skipped).
Tests 49147118699 failed only Ruff formatting of one export-test assertion;
the history security step was skipped. Security 49147118732, installer
49147118728, audio 49147118712 and Cohere 49147118749 passed.
Apply the logged Ruff correction without changing the assertion.

Introduce version 2 of the independent time store, with exact version 1
schema migration, immutable correction revisions and an effective-entry view.
Require explicit operator reason, current original-user binding, authorized
replacement issue, valid integer minutes/date and outside-period acknowledgement.
Allow explicit void or authorized reassignment of a revoked historical issue.
Exports, approval retries and daily sums use the effective rows. Add synthetic
tests for retry/stale correction, void, revoked assignments, identity changes,
daily bounds and migration. No orders code, provider requests or dependencies
changed. Full local checkout unavailable (GitHub DNS resolution fails);
current-head CI and Ruff are required before considering this increment verified.

On 27dab200f7a9dbf078eaa787b101a279888be87e, both Linux platform jobs
passed (Python 3.13: 641 passed, 10 skipped). Ruff lint passed, but the
format check in Tests 49148015124 reported four formatting changes in
test_time_store.py. Apply those exact changes; no production logic change.
Windows and the other workflows were still running when last inspected.

All five workflows passed on 90d78365aa5d9d6f70c9a8191f8d8a8d22d5dcdb:
Tests 49148138180 (all four platform jobs and Ruff/history scan; Linux 3.13:
641 passed, 10 skipped), security 49148138120, installer 49148138100,
CPU audio 49148138115 and Cohere 49148138089. Orders preservation passed.

## Increment 14: consistent catalog generations

Capture bounded CSV bytes once, validate exactly those bytes against a
canonical SHA-256 manifest, and recheck the manifest before returning an
immutable catalog snapshot and fingerprint. Fail closed on missing,
inconsistent, invalid or changing generations. No cached fallback or
automatic file publication; trusted publishers publish the manifest last.
A digest is not a signature or monotonic version. Runtime serialization of
publication and authorization-sensitive writes remains required.
Extend synthetic coverage for catalog revocation, missing files, changed
manifest, invalid catalog, limits, concurrent corrections, transaction
rollback and exports following corrections/voids. No schema, orders code,
dependencies or paid inference changes. Full local checkout remains blocked
by DNS; current-head platform tests and Ruff must verify the increment.

On ad4a9878958e004ca4a34ff3d67617ec4922e80b, both Linux platform jobs
passed. Ruff lint passed, but the formatting check in Tests 49149195012
flagged two files; apply the exact logged changes without altering behavior.
Windows and the other workflows were still running at last inspection.

On c234cf44e969c7e6218358cd69940b2d95baf318, Tests 49149306262 passed
both Linux jobs (3.13: 648 passed, 10 skipped) and Ruff/history scan,
but both Windows jobs failed the catalog revocation test because the
fixture uses CRLF on Windows. The literal LF bytes replacement did not
remove the row. Normalize line endings via text reads and assert the
row exists before replacement. Security 49149306357, audio 49149306274
and Cohere 49149306260 passed; installer 49149306305 was still running.

## Increment 15: evidence retention and private recovery

Add explicit bounded terminal-review evidence purge using a trusted cutoff
and actor, with atomic audit, replay rejection and preserved approved
entries, corrections, deduplication and current authorization checks.
Clear all extraction revision payloads, raw text and candidate references;
do not erase unresolved reviews. SQLite secure_delete is enabled for
time-store writes; this is logical retention, not complete physical
erasure. Retained metadata and correction reasons are still private.
Add independent SQLite online snapshot and checked restore to a new path,
with exact schema/identity, integrity and foreign-key validation and atomic
no-overwrite publication on a hard-link-capable filesystem. No encryption
or automatic schedule; use private directories and separately encrypted
off-host storage, catalog backups and retention. Add synthetic retention,
retry, export, backup/restore and rejection tests. No schema, order code,
dependencies or paid inference changes. Full local checkout remains blocked
by DNS; current-head platform tests and Ruff must verify the increment.

On 8750bfe9e48e6e0c6d1ea0f08f95319b75bcd64c, Tests 49149782265 passed
both Linux jobs (3.13: 656 passed, 10 skipped) and quality-and-secrets.
Windows Python 3.12 failed three recovery cases with EBADF at fsync
of a read-only descriptor; the catalog newline regression passed.
Open the private temporary snapshot in read/write mode for fsync.
No other production behavior changes. Recheck all current-head CI.

On ca6da6639d02ce213a2bc55c6f533d81bee37549, Tests 49149976153 passed
all four platform jobs and quality-and-secrets (Linux 3.13: 656 passed,
10 skipped). Security 49149976158, CPU audio 49149976306 and Cohere
49149976170 passed; installer 49149976243 remained in progress at inspection.
The Windows portability corrections and orders preservation tests passed.

## Increment 16: serialized catalog and authenticated review boundary

Add a single-process catalog coordinator with immutable fingerprint-named
generations, expected-pointer checks and atomic pointer publication.
Hold the same lock through catalog validation and authorization-sensitive
review operations. No cross-process or untrusted-filesystem guarantee.
Add a separate, unmounted bearer-authenticated time operator router with
bounded review listing, evidence detail and explicit revise/approve/reject.
Pin the reviewed fingerprint and revision, recheck current sender binding
and assignment at approval, and derive the audit actor from server
configuration. Add synthetic API and catalog concurrency cases. No orders
code, module selector, production mounting, dependencies or paid inference
changes. Full local checkout remains blocked by DNS; current-head CI and
Ruff must verify this increment.

On 041e5310cd97c02fbc218ee43ae0abede859aa6c, Tests 49150405744
reported only formatting changes in the Ruff check of three files.
Apply the exact formatter changes; the platform test jobs were still
running at inspection. Recheck all current-head CI.

On 3ccbe980b85d27fc1e4e4781d3c40bded399ebf2, Tests 49150532589
passed all four platform jobs and quality-and-secrets (Linux 3.13:
660 passed, 10 skipped). Audio 49150532675 and Cohere 49150532744 passed.
Security 49150532631 failed before the audit because ensurepip in venv
creation received SIGBUS; no dependency finding was produced. Do not
change audit controls; rerun on the next head. Installer 49150532671
was still running. Orders preservation passed in Tests.

## Increment 17: authenticated inbox and durable worker

Add an unmounted source-specific HMAC bridge with bounded signed JSON,
trusted timestamp/date and current sender mapping. Add schema version 3
with exact v1/v2 migration, durable deduplication, bounded pending queue,
three attempts per job and a persisted UTC-day call reservation ledger.
Use one synchronous worker with the catalog lock held through authorization,
the unchanged time privacy pipeline and atomic review staging/completion.
Retry only transport/429/5xx failures; recover interrupted reservations
without refund, clear terminal queue text and persist stable error codes.
No automatic approval, provider calls in CI, production mounting or orders
changes. Add synthetic ingress, budget/retry, crash recovery, rebinding
and migration tests. Full local checkout remains blocked by DNS;
current-head CI and Ruff must verify this increment.

On 8fb1f715097b8b5c65483fe08cc021508b9c68b3, Linux Python 3.13
passed 665 tests (10 skipped); Tests 49151541342 flagged an unused
pytest import before formatting. Add a conflict/retry exhaustion regression
using pytest, apply formatting and verify persisted identity at completion.
Recheck all workflows on the resulting head.

On 3e17cf316d5104da6975ea259ea840227be2449c, lint passed but Ruff
format flagged three files (Tests 49151729097). Apply exactly the
reported formatting corrections. Platform jobs were still in progress
at inspection. Verify current-head CI before further changes.

On 5355ef093d9fdf37b458026b4de9c4b518f9c95f, Tests 49151804459
passed all four platform jobs and quality-and-secrets (Linux 3.13:
666 passed, 10 skipped). Security 49151804339, audio 49151804475 and
Cohere 49151804335 passed; installer 49151804496 remained in progress.
The previous ensurepip failure did not recur. Orders preservation passed.

## Increment 18: close the synthetic M3 integration slice

Roadmap review: M0-M2 are implemented subject to final preservation;
M3 core acceptance is implemented. Increments 13-17 extended operational
safety, but further production-only work would delay M4/M5 without
meeting additional M3 acceptance criteria. Reuse app/worker_runtime.py
for isolated lifecycle with startup recovery and explicit opt-in age
retention. Expire waiting jobs by signed message timestamp (preserve
tombstones), keep running jobs and unresolved reviews. Expose bounded
authenticated export and correction APIs using existing store logic and
current catalog fingerprint; no new dependencies/schema/production mount.
Add synthetic integration tests. No changes to orders behavior.
Do not claim production readiness, hard wall-clock limits or multi-user
authorization. Current-head CI remains required.

On 79d75e046b4f40efe7d21e131f44a0ec45da8c25, Ruff lint passed and
format flagged one assertion in tests/test_time_operator_api.py (Tests
49152262606). Apply the exact formatting correction. Platform tests
were not yet complete at inspection; recheck current-head CI.

On c2bec552b5f73b7dede3c09cbe11251dcf86ab8f, Tests 49152322707
passed all four platform jobs and quality-and-secrets (Linux 3.13:
669 passed, 10 skipped). Security 49152322783, audio 49152322719 and
Cohere 49152322730 passed; installer 49152322714 remained in progress.
Synthetic M3 acceptance is implemented; no functional regression found.
Orders preservation passed. Final M6 equivalence gate remains mandatory.

## Increment 19: M4 explicit issue drafts

Follow MODULAR_DEVELOPMENT.md without expanding runtime infrastructure.
Use the existing new_issue review intent, strict IssueProposal JSON and
a conservative explicit-request grammar with source-exact title and
description. Operator selects a currently assigned project/epic scope.
Add one schema v4 draft table, exact v1-v3 migration, stable database-local
draft:<batch_id> IDs and audited atomic staging that closes the original
as a rejected time claim. Reconcile only to existing authorized issues
in the same scope or reject explicitly; terminal revision is idempotent.
No remote creation, time entry, new worker, API route or dependency.
Synthetic tests cover persistence, explicit intent, conflicting facts,
authorization, export isolation and migration. Current-head CI required.

On 868d97e9a3fc5edb65fc9194122a7502cd379ae3, Ruff lint passed and
format flagged two files (Tests 49152888084). Apply exact formatter
corrections only. Platform jobs were in progress at inspection;
verify the resulting head.

On d6e4b22c134961e7f369ee49f42094d024126079, Tests 49152964947
passed all four platform jobs and quality-and-secrets (Linux 3.13:
677 passed, 10 skipped). Security 49152964955, audio 49152965025 and
Cohere 49152964942 passed; installer 49152964958 was in progress.
Synthetic M4 acceptance passed; orders preservation passed.

## Increment 20: M5 work reports

Add an isolated work-report schema and provider task reusing the unchanged
masking pipeline. Use the validated local catalog and operator-selected
authorized issue as the reference; send only bounded message lines.
Classify exact whole-line evidence; block unsupported, missing, duplicate
or uncertain facts and missing activity. The receipt date is not a work
date. Add independent SQLite report drafts, explicit revision/decision
and deterministic approved JSON/plain text, no template evaluation.
Keep one database per active installation; no new module mounting,
dependency or worker. Use synthetic provider and persistence tests.
See docs/WORK_REPORTS.md for the first representative schema and limits.
Current-head CI required.

On f1126c66c2d55bb9cc1e5648fa0162773c6d1430, Ruff lint passed and
format flagged two locations in app/report_store.py (Tests 49153526160).
Apply exact formatter corrections only. Platform jobs were in progress
at inspection; verify the resulting head.

On 61ab8179354977ba23521c0f6ae9b5dfc4637424, Tests 49153585620
passed all four platform jobs and quality-and-secrets (Linux 3.13:
685 passed, 10 skipped). Security 49153585648, audio 49153585729 and
Cohere 49153585649 passed; installer 49153585657 remained in progress.
Synthetic M5 acceptance passed; orders preservation passed.

## Increment 21: M6 explicit supervised module composition

Add static time_tracking and work_reports specs restricted to explicit
supervised entry points. Reuse TOML and Settings precedence; normal
service remains orders-only, rejecting pilot modules before business
data access. Preflight validates a trusted catalog generation without
opening the database, rejects incompatible output and inactive database
paths/sidecars. Compose only the selected store, coordinator and existing
time queue/drafts. Add local preflight/check command and installed launcher
modes; native smoke prepares separate synthetic state roots and checks
the installed payload without changing the orders service. No new
dependencies or real inference. Ordinary installer setup/service is still
orders-only; do not claim full installer parity. Review historical
benchmark source guards and deadline gap; record acceptance requirements
in docs/MODULE_ACCEPTANCE.md. Verify current-head CI.

On 25acf4cd64eff3941bd59e8c760f963eb8426c0b, Tests 49154484205
flagged two Ruff import layout errors before formatting. Apply the
reported import and layout corrections; no runtime behavior change.
Platform checks were still in progress at inspection.

On 96c7ed0578ffd79dae2b4e43a5ddf92f013990ee, Ruff lint passed;
format flagged two locations (Tests 49154585140). Apply exact formatting
corrections only. The original implementation head passed 690 tests,
10 skipped on Linux Python 3.13, including five new pilot tests and
orders preservation. Verify the resulting head.

On b20de5d25a10f73fea7b619882fa4fc3621b1a3d, Tests 49154667678
passed all four platforms and quality-and-secrets (690 passed, 10 skipped
on Linux 3.13); security 49154667666, audio 49154667665, Cohere 49154667701
and installer 49154667686 were still in progress at inspection.
Orders preservation passed.

## Increment 22: supervised runtime and bounded direct evaluation

Compose an explicit loopback-only pilot application using existing time
ingress, operator routes, queue and worker. Add authenticated report
submission, review, decision and export; the operator supplies the
structured extraction, not an additional inference worker. Reuse the
selected store and catalog coordinator; no orders app changes.
Expose pilot-serve in the installed launcher; normal installer activation
remains orders-only. Add candidate-specific direct evaluation supervisor
with maximum 1800-second budget, child call-time budget, no transport
retries, private flushed rows and authoritative incomplete status.
Test synthetic runtime and hung child. No real model requests.
See MODULE_ACCEPTANCE.md for limitations, especially external local
server lifecycle, declared profile hash, and remaining installer parity.
Current-head CI required.

On 45868979df63cb83440f62497eddb538966cff4e, Tests 49155189359
passed Ruff lint but flagged five formatting-only files. Apply exact
formatter corrections; verify current-head platform and other workflows.

On fdd7c98acb3cc5850ed84368c95ba9a826a890de, Tests 49155306883
passed all four platforms and quality-and-secrets (Linux 3.13:
694 passed, 10 skipped). Security 49155306891, audio 49155306885,
Cohere 49155306881 passed; installer 49155306882 was in progress.
Orders preservation passed.

## Increment 23: recovery, supervised issues and owned native server

Reuse existing checked SQLite snapshot code for report backup/restore.
Extend installed smoke with approved synthetic time/report data and
recovery checks across release update/uninstall in separate state roots.
Expose M4 authenticated local draft staging/read/reconciliation through
the time operator router, no remote mutation. Extend the evaluator
supervisor to own a native direct llama-server child in the same
1800-second budget (optional trusted hash-checked argv profile);
refuse occupied ports, test startup/timeout/cleanup with a synthetic
HTTP server. Native direct children only; WSL wrapper and model identity
verification are still pending. Add frozen baseline worker-body replay
of two synthetic responses using the same current Store, no holdout or
paid calls; independent baseline checkout and captured-response suite
remain required. Current-head CI required.

On 2f11a72765f6a9111ca6fbb07d20a939ce93d77f, Tests 49155911191
flagged an import-order error in the installed smoke fixture. Correct
that and constrain native profile flags to explicit loopback, matching
port/model alias and a local model file, with a synthetic refusal test.
Do not start a live server or evaluator in this round.

The original implementation passed both Linux platforms (700 passed,
10 skipped on Python 3.13), including both worker replay cases and four
recovery/operator/supervisor tests. On f076631aa5565de024af6b03ebd838b10e03bdfa,
Tests 49156073058 passed Ruff lint; format flagged two lines. Apply the
exact formatter corrections and verify current-head CI.

On 6ef5f785bed5c9e253c26abcda784c5896089a64 all five workflows passed:
Tests 49156147657 (701 passed, 10 skipped, Linux 3.13), security
49156147604, audio 49156147619, Cohere 49156147601 and native installer
49156147705. Orders preservation passed.

## Increment 24: native pilots, supervised report extraction and replay

Enable explicit local report extraction via the authenticated operator
with persistent UTC-day reservations, no automatic approval and exact
v1-to-v2 migration. Reuse shared masking and catalog coordinator.
Report backup accepts exact older schema for recovery. Native setup
selects and pins one module, seeds a verified catalog generation, uses
existing LocalService readiness/shutdown and refuses public proxy or
in-place conversion. Extend the installer smoke to exercise each pilot
with independent preserved synthetic state. Verify current-head CI.
Add independent baseline/candidate worker replay in the existing Linux
3.13 CI job (five synthetic cases). Record local binary/model SHA-256
and verify local alias before live calls; run the supervisor inside WSL,
not via a Windows wrapper. No real model or actual WSL instance verified.
Add nine labeled synthetic development cases for time/report validation.
No paid calls or holdout use. See MODULE_ACCEPTANCE.md for remaining gates.

On 350c60b7f28ccd8406a91064ea489462c183ce0e Linux passed 703 tests,
10 skipped; on 932492971792e99f2e9fb513f8b9fa04826d306c all four platforms
passed 704 tests (10 skipped on Linux). Ruff flagged the new import
order; corrected in e37df71442ef4e9e8861dde67dbc4fe60d43b847. Its CI
49157929713 flagged replay loop variable binding; factor each scenario
into a function, with equivalent behavior. Verify current head.

Both Linux platforms passed on e37df71442ef4e9e8861dde67dbc4fe60d43b847
(714 passed, 10 skipped). Independent replay passed all five synthetic
scenarios at the exact baseline/candidate SHAs; replay SHA-256
ec80191fe41d60b1dd6837d4e1c7437ef68e0b71f22326eadf9f9b5c3b5791fe.
On f5a6481b5ef2e6d3c855a577dd8dae916743fce0, Ruff lint passed;
format flagged six files (Tests 49158090252). Apply exact formatter
corrections only; verify the new head.

## Increment 25: offline module scoring and native CI evidence

On 3b9247da025607a4bf1da591e23aff8597df1e2c all five workflows passed:
Tests 49158223590 (714 passed, 10 skipped, 1 warning on Linux Python
3.13; four platform jobs and Ruff/history scan), security 49158223648,
audio 49158223563, Cohere 49158223655 and installer 49158223710.
Independent replay passed all five synthetic cases against baseline
086cae965575cdb34e6ea7d5ca09d58cce180a61; replay SHA-256
ec80191fe41d60b1dd6837d4e1c7437ef68e0b71f22326eadf9f9b5c3b5791fe.
The installer log confirms both native pilot install/update/uninstall
lifecycles and the original orders interrupted-update recovery.
This is synthetic native parity, not production acceptance.

Add the offline scoring helpers and a local JSONL aggregate command for
time and reports, including coverage/errors, joint exact entries, report
fields/references, unsupported or duplicate evidence and review counts.
Integrate with the nine development oracle cases and separate explicit
report gold facts; R04 intentionally omits a required measurement in
the oracle. Seven isolated tests passed on Python 3.13.5; exact published
scorer and unit-test blobs match the locally tested files. The execution
sandbox cannot clone GitHub (DNS) and has no Ruff, so full-suite,
validator-integration and Ruff verification rely on new-head CI.
No production runtime, orders LLM, historical launchers, workflows,
dependencies or database schema changed. No live/paid calls or holdout use.

On 68af936a62bf4b5a52e8e95858f66dc22aaf6976, Tests 49160310004
passed both Linux platform jobs (721 passed, 10 skipped, 1 warning on
Python 3.13), including the nine validator/scorer integration cases.
Independent replay passed all five cases, with the same replay SHA-256
as increment 24. Ruff lint passed; format flagged exactly one list
comprehension in scripts/module_evaluation.py. Apply only that exact
formatting correction and recheck all five workflows on the new head.
Seven isolated scorer tests passed again after the correction.

## Increment 26: interrupted native pilot update coverage

At increment 25 head a727ffeca373c28f0d3f6d7f5e95579acca5dba9,
Tests 49160495365 passed all four platform jobs and quality-and-secrets
(721 passed, 10 skipped, 1 warning on Linux Python 3.13).
Independent replay passed five synthetic scenarios with unchanged
replay SHA-256 ec80191fe41d60b1dd6837d4e1c7437ef68e0b71f22326eadf9f9b5c3b5791fe.
Security 49160495621, audio 49160495373 and Cohere 49160495343 passed;
installer 49160495456 was still running at inspection; its outcome is not claimed.
No completed check demonstrated a regression.

Extend only the existing Windows installer smoke. For each native pilot
reuse the ordinary update invocation after reproducing the journal,
stopped service and removed tasks boundary. Verify recovery/commit,
module identity, isolated database, approved synthetic records, unchanged
configuration and catalog pointer, absence of public ingress, and cleanup
on uninstall. No additional installer invocation or workflow, no orders
runtime or LLM modification and no model benchmark or holdout use.
Source review against lifecycle.ps1, install.ps1 and unregister.ps1
completed; the Linux execution sandbox has no Windows PowerShell or
native installer environment. The new smoke is pending Windows CI.

## Next increment

Verify all five workflows on the exact increment 26 head, especially
the separate interrupted-update recovery markers for time_tracking
and work_reports. Correct only concrete regressions. If the native
smoke succeeds, do not add redundant synthetic acceptance infrastructure.
Actual WSL/local model profile, private historical captured-response replay,
separate unseen time/report datasets and matched orders holdout require
maintainer-approved data/configuration. Do not consume holdout, make real
or paid calls or merge without explicit authorization.

## Validation and continuation

Use Python 3.12/3.13 and CONTRIBUTING.md commands. No real data, API keys
or paid inference in CI. The development branch and PR are authoritative;
refresh their current SHA and CI before further edits. Full suite and Ruff
must pass on the current head; the isolated execution environment cannot
clone GitHub due to DNS restrictions. Do not merge without applicable
authorization and verified checks. Real-model tests are deferred until
the bounded benchmark runner exists; no Work or Codex is needed here.
