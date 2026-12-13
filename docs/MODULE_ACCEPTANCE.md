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
