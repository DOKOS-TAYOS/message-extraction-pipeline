# Supervised module acceptance (M6)

M0-M5 synthetic implementation is not production acceptance. Start with
explicit local module selection and database isolation, then complete runtime
composition and packaging gates before any pilot with real data.

## Explicit local configuration

The ordinary service, installer setup/update, proxy and demo still select
orders only. Omitted module retains the legacy orders settings. The
supervised module command reuses Settings.from_env and the same TOML
precedence; it must explicitly select time_tracking or work_reports.
Use a separate private, existing DATA_DIR for each pilot, with a prepared
immutable catalog generation and current pointer under DATA_DIR/catalog
(see TIME_TRACKING.md). Use DEMO_MODE=1, AUTO_ACCEPT=0, no fallback or
order instructions. Example non-secret TOML:

```toml
[task]
module = "time_tracking"
[output]
format = "csv"
```

For work_reports use json or text. The command chooses the first format
if no output is configured. Preflight validates the configuration and
catalog without opening the database. Check initializes only the
selected database and checks its schema. Both reject any known inactive
database filename or sidecar. Do not copy real data into fixtures.

```sh
python -m scripts.module_pilot preflight
python -m scripts.module_pilot check
```

The Python composition returns one catalog coordinator and the selected
store; for time it also returns the existing queue and issue draft store.
No provider or network is started by either command. The existing
application factory rejects pilot modules even when supplied as Settings.
No production service, new worker, UI or remote ingress is enabled here.

Native installer packaging already includes tracked top-level app and
scripts Python files. Explicit pilot-preflight / pilot-check modes in the
installed launcher exercise the same code in a separate synthetic state
directory. The existing installer test checks both modules using the
installed interpreter and launcher. Ordinary setup and scheduled service
still require the orders Excel catalog; do not claim new-module installer
activation or LocalService pilot validation based on this check. Do not
change an existing orders installation's module in place.

## Acceptance and evaluation gates

- Current SHA: all five workflows, frozen orders guards and synthetic
  provider parity. Keep the existing orders holdout unchanged.
- Complete module-specific composition with explicit startup and shutdown,
  private configuration and no inactive database initialization. Verify
  native install/update/recovery/removal for each selected module before
  claiming installer parity. No production activation until supervised.
- Preserve exact database identity/schema; verify backup/restore and
  migration with synthetic approved data, including report drafts.
- Use identical captured model responses for full-worker replay at
  baseline and candidate. The existing frozen provider comparison is
  partial evidence; do not substitute historical aggregate accuracy.
- Existing benchmarks/orders/run_local.py and run_cloud.py are frozen
  historical launchers with source guards, model/fixture checks and
  approval gates. bounded_direct.run_cases checks a deadline between
  cases but evaluate does not pass one; a stuck call cannot be stopped by
  that check. scripts/evaluate.py also lacks a hard total deadline.
  Keep them unchanged until a candidate-specific supervised runner exists.
- Before a live run implement and test a 1800-second outer supervisor
  covering startup, inference, finalization and cleanup; propagate a
  remaining-time budget per call and disable hidden retries. Reserve
  finalization time, kill only owned processes on expiry, preserve
  incomplete private rows and never label a partial run complete.
- Freeze source SHA, dataset hash, prompt/config, model/quantization and
  catalog. Compare configured GPT-6 Luna and Qwen3.5-4B one at a time
  using matched settings and the 75-case orders holdout. Record exactness,
  mandatory review recall, unsafe-without-review, latency, usage,
  coverage and errors; investigate regressions. Time/report datasets
  must be separately labeled and kept apart from development fixtures.
- Explicit authorization is required for any paid inference and the
  final merge. This increment runs no live model evaluation.

The installer smoke and current-head CI remain pending at publication.


## Supervised runtime and bounded evaluator (increment 22)

Explicit `python -m scripts.module_pilot serve --port 8001` binds only
to loopback with access logging disabled. The installed launcher supports
pilot-serve (port 8001). Use a separate private data root and independent
MEP_PILOT_TOKEN (32+ ASCII characters). Time tracking requires the existing
JSON_SOURCES mapping, independent source HMAC secrets, AI_PROVIDER=llama_cpp
with a validated loopback endpoint, and a positive AI_DAILY_CALL_LIMIT.
It composes the existing ingress, worker, review and CSV/correction routes
using one store and catalog coordinator. Cooperative shutdown fails visibly
if the worker is still running. No cloud provider is selected by this CLI.
Report pilots use authenticated operator-submitted structured drafts, current
catalog fingerprint, revision/approval and JSON/text export; automatic
report inference and M4 remote operator routes are not enabled. The existing
local extraction and draft APIs remain available. No public proxy, scheduled
pilot service, installer setup conversion or multi-user authorization.
These are supervised local interfaces, not production deployment.

`scripts.bounded_evaluate` is a new candidate-specific direct orders runner;
the historical benchmark and production inference code remain unchanged.
It requires a clean pinned source SHA, exact dataset SHA-256, expected
case count, explicit model and declared model-profile SHA-256, a new private
report directory and --run. Cloud requires separate --allow-paid-api.
One configured OpenAI or loopback llama.cpp model, no fallback, no automatic
acceptance, no transport retries. The parent starts the clock before source
verification, supervises a single owned evaluator child and reserves time
for finalization and kill/reap. The child caps HTTP timeouts by remaining
call time and flushes private case rows. supervisor.json is authoritative;
a partial or failed child cannot be marked complete merely by existing
case rows. The synthetic timeout test terminates a sleeping child.
This is a process deadline under normal OS scheduling, not a guarantee
against kernel/filesystem hangs. The child must not spawn descendants.
An already running llama-server is external; its startup/shutdown and
remote service cancellation are not covered. The profile hash is a declared
fingerprint, not independent verification of the running server. Before
live acceptance verify the actual model/profile and supervise any owned
server lifecycle as part of the same budget. Direct evaluation is not the
full-worker replay, and time/report evaluation remains pending.


## Recovery and owned native server (increment 23)

The report database now has the same checked, no-overwrite backup/restore
mechanism as time tracking, with its own exact schema and application ID.
Keep catalog generations, backups and private data protected separately.
Restore only to unused paths while the target is offline; backups are
plaintext and require external encryption. The Windows smoke seeds
approved synthetic time and report records in isolated roots, opens those
roots using the updated installed interpreter, and checks backup recovery
after update and uninstall. This advances installed-payload parity, not
native pilot setup or scheduled-service parity.

The existing authenticated time operator router includes issue-drafts
GET/POST and resolve POST. Stage requires exact review revision, catalog
fingerprint and strict proposal; reconcile only to an authorized existing
issue in the same scope or reject explicitly. No remote creation. Report
operator-submitted extraction remains the supervised flow; no automatic
report inference is enabled.

The bounded evaluator can now optionally own a native llama-server
process from a trusted absolute executable argv JSON profile
(--native-server-profile, matching --profile-sha256). Only IPv4 loopback
llama_cpp is supported. The profile permits only the known native launch
options, requires explicit loopback host, matching port and model alias,
a local model file, and disabled web UI. It refuses an occupied port,
bounds startup and
evaluation by the same budget, monitors direct-child exit and kills/reaps
only the owned native server and evaluator. No shell, WSL wrapper or
child descendants; a WSL-hosted server needs the existing Linux-side
supervisor adapted and tested separately. The TCP readiness probe does
not verify actual model identity or quantization; the operator must
verify those before live acceptance. Synthetic tests exercise a hanging
evaluator and owned local HTTP process, not a model.

A frozen baseline worker body and LLM facade replay identical synthetic
provider output through persisted jobs and compare review state,
proposal, masked result and usage. Both use the current store and
dependencies; this is stronger than facade parity but not an independent
baseline checkout/full captured-response suite. The private captured
responses and matched holdout remain unconsumed.


## Explicit native pilots and independent replay (increment 24)

Native setup selects the module from the authoritative existing environment
and TOML; orders remains the default. For a new pilot provide .env,
pipeline.toml selecting time_tracking or work_reports, and the published
data/catalog generation/current pointer. Setup copies only the verified
current generation, pins an installation-module marker and refuses
inactive database paths or a module change. No Caddy or public ingress
for either pilot. The same LocalService task, release slots, /ready and
stop.request lifecycle are reused; native service listens on port 8000.
Manual pilot-serve still defaults to 8001. Configure the independent
MEP_PILOT_TOKEN and, for time, source secrets and a local provider/budget.
Updates and uninstall preserve state. The extended native smoke runs the
two selected modules after the original orders lifecycle, preserving all
three synthetic state roots. Do not claim parity until that smoke passes.

Work reports now support POST /api/v1/reports/extract on the authenticated
operator router when a loopback llama_cpp provider and positive daily
call limit are explicitly configured. It reuses the masking pipeline and
catalog lock, reserves one persistent UTC-day call before inference, returns
the existing identical draft without inference, and charges failed attempts
without hidden retries. Schema v2 migrates the exact v1 schema. Backup
validation accepts exact v1/v2; restored v1 migrates on opening. Manual
submission remains available. HTTP timeout bounds provider waits, not
kernel hangs; this is a supervised runtime call budget, not the live
benchmark process deadline.

Independent synthetic worker replay executes a baseline and exact candidate
checkout in separate Python subprocesses with distinct databases. The
baseline captures the full provider request and synthetic response; the
candidate consumes the identical captured payload. Five scenarios include
new, ambiguous, modification, non-order and auto-accept settings. Compare
request/schema, job/review state, proposal, result, orders, audit and usage.
The existing Linux Python 3.13 CI job fetches the two exact Git revisions
and runs the comparison. No network provider, private response or orders
holdout is used. This is independent-checkout synthetic evidence, not the
full historical captured-response corpus or real-model equivalence.

For WSL run scripts.bounded_evaluate entirely within the distribution,
using its Linux Python, checkout and native Linux llama-server binary;
do not launch wsl.exe from the Windows parent or terminate a distribution.
Provide --native-server-profile, --native-executable-sha256 and
--native-model-sha256. The executable and model file hashes are checked
within the original 1800-second budget before launch; the child verifies
the /v1/models alias before any inference. No Windows PE executable from
WSL. Model files and profile must remain trusted and immutable during run.
Synthetic Linux/native tests are not validation of the maintainer's WSL
configuration or actual Qwen3.5-4B quantization. No live run is authorized.

tests/fixtures/module_development.jsonl contains nine explicit synthetic
development labels (five time, four report). Time expected entries use
issue ID/date/integer minutes and every case requires human review;
reports use exact line facts, reference and blocked/unblocked validation.
The oracle tests exercise deterministic validators, not model accuracy.
These cases are public development fixtures, never a holdout. Separate
unseen datasets and scoring remain required before comparing models.

## Offline scoring and native lifecycle evidence (increment 25)

On exact head 3b9247da025607a4bf1da591e23aff8597df1e2c all five workflows
passed. Windows installer run 49158223710 successfully exercised native
install, update and uninstall for both pilot modules, with separate
preserved synthetic state, and the original orders recovery/update/removal
lifecycle. This establishes synthetic native installer lifecycle parity,
not production acceptance or recovery from every failure for each pilot.
The report and time backup/restore checks remain synthetic.

The offline scorer consumes trusted independent gold labels and normalized,
restored local predictions. It does not call models, load the orders
holdout automatically, approve drafts, or record individual case evidence.
For example, with explicitly prepared local JSONL files:

```sh
python -m scripts.module_evaluation labels.jsonl predictions.jsonl
```

Labels use case_id, module and expected_review; time labels contain
expected_entries (issue_id, work_date, integer minutes). Report labels
contain text, expected_reference and expected_facts (line, kind, evidence).
Predictions use the same case_id, explicit review boolean and either
entries or facts plus reference for reports. A failed attempt can instead
have error=true. Missing cases and errors are reported separately. The
summary prints per-module aggregate counts only; joint multiset matches
do not inflate recall with duplicate predictions. Report reference,
unsupported evidence, duplicate evidence, uncovered lines and the required
activity field are counted separately. Required-review and unsafe-without-
review counts cover scored predictions only; missing and failed cases
remain outside that denominator. An exact label match is not permission
to approve, and evidence matching is not semantic entailment.

The nine public development cases exercise real deterministic validators
with hand-written oracle responses, not model accuracy. Report gold facts
are explicit, including the deliberately omitted measurement in R04.
The existing supervised runtime review tests remain distinct from the
scorer's review flag. The offline scorer is not a live module benchmark:
latency, usage, actual WSL/model profile, private captured-response replay,
independent unseen datasets and matched holdout results are still pending.
No real or paid inference or holdout consumption is authorized here.

## Interrupted native pilot updates (increment 26)

Extend the existing native installer smoke for both time_tracking and
work_reports. After seeding an approved synthetic record, save the
deployment journal, stop the selected service and remove its tasks.
Require the interrupted state (journal present, tasks and listener
absent), then run the same update EXE already used by the smoke. Require
a different active release, cleared journal, correct selected module,
no public ingress, exactly the selected database and preserved approved
data. Check SHA-256 of the private configuration, module marker and
catalog pointer across recovery and uninstall without logging contents.
After uninstall also require both release slots and the journal absent
and the selected database still present before reopening it.

This simulates the same interrupted-update boundary previously exercised
for orders. It does not simulate a power failure at every possible point
or add an installer invocation, workflow, runtime or dependency. The
existing backup/restore and migration tests remain in place. Native
Windows CI on the exact new head is required before claiming that both
pilot recovery scenarios passed. No provider is called by the new
recovery test steps; production or real-model acceptance remains pending.
