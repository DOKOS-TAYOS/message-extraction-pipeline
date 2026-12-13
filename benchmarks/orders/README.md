# Order extraction benchmark: completed evaluation

**Status (2026-12-13):** development tuning and the final one-shot synthetic
holdout comparison are complete. See [final results and decision](#final-results-and-decision)
and the [evaluated deployment configuration](../../docs/CONFIGURATION.md#evaluated-order-profile).
The chronological checkpoints below preserve historical evidence and commands;
they are not instructions to rerun paid or holdout evaluations. No further
inference is authorized by this record. Integration into main remains pending.

## Frozen baseline (2026-12-12)

Text-only order module. The original source is
`3cb999071ff8dbebeb43d3e6a80719884e6eaf7a` (prompt 1.3).
Future modules are separate installations with a fixed business task per
input channel; no cross-domain intent router. Audio and the private 75-case
holdout are excluded.

The 720-call Cloud experiment cost an estimated USD 0.185432. The 21 oracle
corrections are in [label-changes.json](label-changes.json). The original
datasets and results remain frozen; see [dataset-hashes.json](dataset-hashes.json).
Cloud aggregates: [cloud-baseline-v2.json](results/cloud-baseline-v2.json).
The first local run failed all 16 generations at the 2,000-token output cap,
median 21.8 s. Disabling reasoning and using the Marketing Web Analytics
llama.cpp profile recovered valid output without changing production code.
The completed local baseline is [local-diagnostic-v2.json](results/local-diagnostic-v2.json)
at `e49d01c030bac8931c180e878fdc8f9fe894a5a1`.

| Suite | Cloud exact | Qwen exact |
| --- | ---: | ---: |
| Legacy full, Cloud only | 329/360 | Not run |
| Expanded full, Cloud only | 259/300 | Not run |
| Paired legacy | 13/16 | 8/16 |
| Paired expanded | 19/23 | 15/23 |
| Paired direct total | 32/39 | 23/39 |
| Paired worker | 9/9 | 6/9 |

Qwen had 0 inference errors in the 48 paired evaluations, 3 missed mandatory
reviews and 3 incorrect outcomes without review across the direct and worker
suites (counters may overlap). Median legacy latency fell to 1.688 s.
The reasoning-only and full-profile smoke tests both had 2/3 exact and
3/3 valid responses. The worker uses simulated manual approval/correction
to restore the fixed gold context after each turn, not autonomous state
propagation. These synthetic suites are correlated; do not infer production
safety or population accuracy. Keep automatic acceptance disabled.

## Completed increment: explicit unit aliases

Production changes in the first candidate recognize `docena/docenas` and
`lata/latas` as equivalent, without converting dozen to units or changing
numeric evidence. See [local-unit-alias-v1.json](results/local-unit-alias-v1.json)
and [local-unit-alias-cases-v1.json](results/local-unit-alias-cases-v1.json).
The measured source revision was `14d7993513f5d7e940e89b96481c8f5be632c58e`;
the result commit was `2d7236a0f7f50042029df4a23aa1faf01b9612dc`. Maintainer reports 98
directed tests and fixture verification passed; two Ruff import-order blocks
were reported. All 48 paired case diagnostic records match the original
[local-cases-v2.json](results/local-cases-v2.json) exactly. No accuracy or safety
gain in the paired sample. The nine alias focus cases yielded 7/9 exact,
0 unsafe without review and 0 missed required reviews; no local pre-change
measurement of that full focus suite is available. The focus suite overlaps
the paired expanded suite at expanded-283; keep its metrics separate.

The nine focus cases were selected from archived Cloud rows associated with
`incompatible_unit` and a missing expected dozen/can line: expanded-021, 035,
052, 063, 103, 186, 262, 283, 288. They were copied verbatim from the frozen
expanded dataset. Raw extraction operations were not archived.

## Completed increment: review-only semantic guards

The local results at [review guard v1](results/local-review-guard-v1.json)
and [case diagnostics](results/local-review-guard-cases-v1.json) are linked
to source `22fdc1fa0c3b90241dc2be3aaddb711430dfafa6` and result commit
`1dc4ab58d8dadde78267130140f1e8d2acddbadf`. Maintainer reports 114 directed tests, Ruff and fixture
verification passed. All 48 paired predictions retain their exactness:
29/48 exact, 0 inference errors. Reviews rose from 21 to 25; mandatory-review
misses and wrong unreviewed outcomes fell from three each to zero.
Three date requests (synthetic-012, expanded-189, expanded-197) and one
total-quantity change (worker-01-turn-3) now require review. The separate
alias focus remains 7/9 exact. These narrow checks are not a safety guarantee.

## Completed increment: observation before optimization

Source `8b423d55ef7eb42aeeaeda3cd930eb8c8c7a6d7b`, results
[`local-observability-v1.json`](results/local-observability-v1.json) and
[`local-observability-cases-v1.json`](results/local-observability-cases-v1.json),
commit `0e156f43369574728004b97f1fa28b57b04f89e9`. Maintainer reports 140 tests, Ruff and fixture hashes
passed. The 57 paired records (including the overlapping nine-case focus)
are identical to review guard v1 apart from newly captured trace fields:
29/48 exact in the main suites, 7/9 in the separate focus, no inference
errors, no missed required reviews or wrong unreviewed outcomes.

Runtime now shares safe validation codes with the evaluator and distinguishes
known incomplete responses, output limits, invalid JSON and schema failures.
Synthetic-only private reports preserve the direct post-restoration extraction
and the worker's masked stored extraction. Direct extractions can be replayed
through the validator without inference. The ordinary evaluator does not
capture extraction text by default. Keep these reports private.

Observed failure families:
- New order with set on absent lines: expanded-283, worker-03-turn-1,
  expanded-103 (focus). The current validator requires add to create a line.
- Full cancellation with remove operations: synthetic-013, expanded-206.
- Partial cancellation classified as cancel: expanded-205.
- Line removal classified as non_order: synthetic-009, expanded-148,
  worker-03-turn-3.
- Explicit final total interpreted as add: worker-01-turn-3.
- Existing order modification classified as new: synthetic-007.
- Relative delivery date omitted: synthetic-012, expanded-189.
Other failures include contextual corrections and reviewed ambiguous requests.
Trace data identifies actions and date presence, not the exact quantities or
evidence. Do not equate every non-exact result with a harmful proposal.

## Completed increment: action-contract clarification

The experiment at `f08b4cf76b163b5d4f9ea804d70e1d29c017d3c6` used only
[action-clarification-v1.txt](action-clarification-v1.txt) through the existing
trusted TASK_INSTRUCTIONS_FILE. Results at `3109bd9a8b98a2ed28406cbe6c9ea1f3f8df35c4`:
[summary](results/local-clarification-v1.json),
[cases](results/local-clarification-cases-v1.json). Ruff and fixture hashes
passed per maintainer. The main 48 cases improved from 29 to 36 exact (eight
repairs, one regression), with 21 reviews instead of 25; the overlapping focus
improved from 7 to 8/9. No inference errors. The model now emits valid add
operations for new lines and empty operation lists for complete cancellation.
Keep the clarification as a candidate, not an accepted production default.

Two exact line-removal outcomes (expanded-205 and worker-03-turn-3) missed
mandatory review labels. Other line-removal fixtures have expected_review=false.
This is a business-policy question, not evidence that these exact proposals
are wrong. Do not silently relabel or impose a special rule for the two cases.
A uniform review policy for complete line deletion would add two reviews on
this sample; defer adoption until the policy is agreed.

One wrong unreviewed result (worker-02-turn-2): "Suma 2 kg de Patata" was
extracted as subtract. The previous gold snapshot had 3 kg; the intended total
is 5 kg. The validator grounds quantity and unit but did not check the
direction of explicit arithmetic. This is separate from the review-label issue.

## Completed increment: quantity-direction review, offline

Source `0cd11ca52ef8a9a0e3704bd844e1b57330111f5a`; result commit
`abc2c5f43c207b4c22fa6ecc2a79231c6a20f3d2`. See [offline replay](results/local-direction-replay-v1.json).
Maintainer reports 117 targeted tests, Ruff and fixture hashes passed.
All 57 captured cases reproduced with unchanged proposals; only
worker-02-turn-2 gained review. No new inference or holdout use.
The main 48 cases remain 36 exact; reviews increase from 21 to 22,
wrong unreviewed outcomes fall from one to zero, and mandatory-review
misses remain two. The focus remains 8/9 exact.

The review-only guard detects explicit opposing add/subtract directions
for existing orders using a small set of direct verbs and numeric
arguments. It is not complete linguistic validation. The two exact
line removals missing mandatory review labels remain a policy decision;
do not change labels or production deletion policy to fit the sample.

## Broader frozen development evaluation

Freeze the current source, prompt 1.3 plus action-clarification-v1.txt,
catalog, model, provider profile and review policy. Evaluate the complete
360 legacy and 300 expanded cases locally, not the private holdout.
These development suites include the paired sample and correlated
templates; they are not independent generalization evidence.
Compare against the historical rescored Cloud baseline (329/360 and
259/300), noting that the Cloud experiment predates the new validation
and clarification. No new Cloud inference or claims of matched current
configuration. Do not combine the overlapping focus with these totals.

## Next local execution

Use the original clean Windows/WSL checkout and existing environment.
Check Ruff and fixture hashes:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
```

Run the expanded suite first, then legacy, in separate supervised runs
with the established 30-minute cap **per run** after preflight:

```powershell
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --full-suite expanded-main-300 --minutes 30
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --full-suite legacy-360 --minutes 30
```

Each run verifies unchanged source, fixtures and clarification against the
direction-replay checkpoint, plus model/build/catalog preflight. It performs
three smoke cases followed by the named full direct suite only, with the same
llama.cpp profile, context 16384, temperature 0, output cap 2000, timeout 120 s.
The existing worker replay is retained separately; do not rerun it here.
Keep private extraction reports for offline analysis. Stop if checks fail,
a run exceeds its cap, or server cleanup fails. Do not silently change
the timeout, settings or datasets. Do not publish incomplete results as
complete; record only a sanitized blocker and completed counters.

For each completed suite, run the existing exporter with the printed private
run directory:

```powershell
.\.venv\Scripts\python.exe benchmarks/orders/case_diagnostics.py --run-dir <run-directory>
```

Inspect the two allowlisted files per suite and publish only:
- benchmarks/orders/results/local-full-expanded-v1.json (public-summary.json)
- benchmarks/orders/results/local-full-expanded-cases-v1.json (public-cases.json)
- benchmarks/orders/results/local-full-legacy-v1.json (public-summary.json)
- benchmarks/orders/results/local-full-legacy-cases-v1.json (public-cases.json)

Keep raw captures, evidence, messages, quantities, paths, provider bodies,
logs and credentials private. Verify server closure after each run and
clean checkout, commit only the reviewed results to this branch, and report
the remote SHA. No code edits, model downloads, paid calls, holdout or merge.

## Decision gate

Inspect failure families and review counts on the broader suites before
changing the candidate again. Report exactness, valid-response coverage,
wrong unreviewed outcomes and mandatory-review misses separately. Treat
complete line-removal review as an unresolved business policy, not a reason
to revise the frozen oracle. Keep automatic acceptance disabled.
Only freeze a final candidate for independent holdout after broader
analysis and an agreed review policy. No further architecture unless
evidence justifies it.


## Full-suite checkpoint and next local execution

Expanded results at `25f3dd25a3c9b71de3d923bf0390bf940d35e4c1`:
[summary](results/local-full-expanded-v1.json),
[cases](results/local-full-expanded-cases-v1.json).
Source and benchmark revision `2e96dbd06c4adc748dfa54b80f4d535a4f311e5c`;
same clarification, model, build, catalog and review policy as the frozen
candidate. The expanded run completed 300 rows with 247 exact, 297 valid
predictions, 171 reviews, 100/104 mandatory reviews detected and zero
wrong unreviewed outcomes among 129 unreviewed rows. Median and p95 case
latency were 1.687 s and 2.360 s. All three errors (expanded-298 through
expanded-300) are consecutive inference timeouts. Of 53 non-exact cases,
32 have ambiguous gold intent, 13 have a date-only mismatch with matching
intent and lines, three are timeouts and five are other extraction errors.
All 37 ambiguous gold cases require review; 242/263 non-ambiguous gold
cases match exactly. These are development results, not independent
generalization or production-safety evidence. The historical Cloud score
is 259/300 with earlier source/prompt. The four missed required reviews
are exact whole-line removals, and there are 12 unreviewed remove cases
in total; a blanket remove-review policy would add 12 reviews. Do not
change labels or policy before that decision.

Maintainer reports the subsequent legacy run stopped at 18/360 rows under
the 30-minute cap. Its partial report remains private and is not a full
measurement. The cause of the slowdown is unknown; consecutive expanded
timeouts and the legacy slowdown warrant diagnosis before another full run.

## Development contract: improve both models

ChatGPT owns design, error analysis, code changes, tests and interpretation.
Codex is a single GPT-6 Luna executor of prepared commands on the maintainer's
machine: synchronize, run checks/inference, preserve private evidence, publish
only the explicitly allowlisted result and return its SHA. If a command fails,
report a bounded blocker; do not redesign, edit production code, select another
model or delegate. GitHub is the coordination channel; credentials, raw logs,
extractions and private data remain local. Keep this checkpoint current.

The project improves Qwen 3.5 4B and Cloud GPT-6 Luna independently against
their own historical baselines. Cloud is not merely a fixed comparator.
The shared changes to unit normalization, semantic validation and observation
must be evaluated for both providers. Prefer a single call, shared contract
and validation; specialize model instructions only for demonstrated failures.

[Historical Cloud failure diagnostics](results/cloud-baseline-diagnostics-v2.json)
were derived offline from 660 archived rescored rows, verified against frozen
labels, dataset hashes and aggregate counts. No new paid calls. These reports
are historical, not a current-candidate comparison. Raw extractions were not
archived for that baseline. For the new Cloud candidate, prepare the same
synthetic case-level diagnostics and private structured extraction capture
as for local, with explicit provider/model preflight and approved call/cost
limits. Compare the same 39 paired direct cases and nine worker turns first
(and the separate alias focus if useful); then broaden to both full datasets
only after reviewing results. Keep model identity, prompt hash, source revision,
dataset/catalog hashes, accuracy, review misses, wrong unreviewed outcomes,
latency, tokens and actual/estimated costs separate for each provider.
Do not start paid inference without explicit approval for that run.
No automatic acceptance or holdout use until the final candidate and review
policy are frozen and independently evaluated. Do not trade safety or
availability for exactness or tune the gold labels to the predictions.

### Completed local execution: collect offline runtime evidence

Run only these commands in the clean development/order-benchmark checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.runtime_diagnostics
```

The collector automatically locates the published expanded run and the
interrupted legacy run, verifies the fixture prefix and metadata, and exports
only fixed diagnostic codes, synthetic case IDs, counts, latency and log
signal positions. It does not interpret logs or claim a root cause; patterns
are non-exhaustive and may overlap. Missing/ambiguous runs and incomplete
artifacts are explicitly reported. A partial suite is never a full result.
It does not start llama.cpp, send model requests, read the holdout, change
runtime settings or stop unrelated processes.

Publish only benchmarks/orders/results/local-runtime-diagnostic-v1.json
after inspecting it for privacy; commit it to this branch and return the SHA.
Do not stage anything else. If Ruff, fixture hashes or the collector fails,
stop and report the blocker; do not modify code or rerun inference.
Do not overwrite a prior diagnostic. ChatGPT will interpret the report
and prepare any targeted probe or correction in a new commit. The earlier
full-run instructions are preserved for reproducibility, not authorization
to repeat them now. No paid calls, holdout use, production edits or merge.



### Completed local execution: recover legacy evidence and bounded runtime probe

The diagnostic at [47c7eaa](results/local-runtime-diagnostic-v1.json)
confirmed 300 expanded rows, 891.796 seconds accumulated case time and
three consecutive timeouts (360.109 seconds). No CUDA/OOM pattern was
observed. The server has 300 prompt/generation timing pairs, consistent
with the 297 valid cases plus three smoke cases, but counts alone do not
establish which requests were processed. The final three cancellation
signals cannot establish root cause. The legacy collector matched no
run; this does not establish that the partial rows are missing.

First collect v2 from the retained data. It discovers legacy candidates
from matching fixture/provider/model/prompt metadata rather than requiring
a particular final summary. Missing or unmatched source metadata is
reported, never treated as verified. It does not infer a root cause.

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.runtime_diagnostics
```

If all checks pass and port 8080 is free, run the prepared short probe:

```powershell
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --runtime-probe --minutes 10
```

The same frozen model, profile, prompt and validator are used on a fresh
owned server. Three smoke cases precede expanded-297..300 and
synthetic-001..020 (24 probe cases). The probe stops after two inference
errors or an unavailable endpoint after an error; it measures the loopback /v1/models endpoint from Windows and WSL
at start, after errors and at end, without copying HTTP bodies or logs.
A successful probe does not establish long-run stability. Do not repeat
full suites, change runtime configuration, restart WSL or stop unrelated
processes. Preserve raw synthetic captures privately.

Publish only:
- benchmarks/orders/results/local-runtime-diagnostic-v2.json
- The new probe run's public-summary.json copied to
  benchmarks/orders/results/local-runtime-probe-v1.json, if generated.
  A blocked or partial probe must retain its actual status.

Check privacy and server shutdown, stage only the two named reports and
commit to development/order-benchmark. Return the remote SHA. If checks
or cleanup fail, stop; no source changes, paid calls, holdout or merge.
ChatGPT will review the results and own any subsequent fix.

Cloud evaluation remains a separate workstream, not gated on completing
the local legacy suite. The next paid comparison should first evaluate
the current shared candidate on the 39 frozen direct paired cases
against historical Cloud 32/39. Prepare the isolated Cloud launcher and
cost/call bounds before requesting approval; do not make new paid calls
in this local diagnostic round. Use the same safe diagnostic contract
for both providers and keep the historical baselines unchanged.


### Completed local execution: runtime checkpoint

At `b3843bd6083db0bf3e50f5dd075a4d491bb71221`, the recovered legacy prefix has four valid/exact
rows followed by fourteen consecutive timeouts (synthetic-005..018).
The expanded run also ended with three consecutive timeouts. The logs
have seven and 300 timing pairs respectively (including smoke), not
proof of the transport root cause. The fresh probe completed all 24
cases, 21 exact, zero inference errors or review misses. All 17
previously timed-out case IDs returned valid predictions; the three
expanded errors became exact. Windows and WSL were healthy at both
checks. This demonstrates recovery, not long-run stability.

The full direct benchmark now stops after two consecutive failed cases.
It retains the existing private report format and records planned cases
and completion status; a partial result is not exportable as complete.
No production, prompt, fixture, model, timeout or provider changes.
No automatic retries, restarts or splicing earlier runs.

Run the following from the clean checkout. **Do not stage any report
until both commands requiring a clean checkout have finished.**

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q tests/test_bounded_order_benchmark.py
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --full-suite legacy-360 --minutes 30
.\.venv\Scripts\python.exe -m benchmarks.orders.run_cloud
```

If a check fails or the local server does not close, stop and report.
If the local run completes all 360 cases, export with the existing
case_diagnostics.py --run-dir command; otherwise keep the partial rows
private and publish only its actual public-summary.json as
local-full-legacy-attempt-v1.json. Do not retry a blocked run.
The Cloud command is strictly offline by default, using MockTransport,
not credentials or network. Its fake HTTP 400 responses are preflight
checks, not evaluation errors. It checks all 39 actual masked request
shapes, byte bounds and output caps using the existing adapter.

Publish only the allowlisted files below, after both executions:
- benchmarks/orders/results/cloud-paired-preflight-v1.json
- benchmarks/orders/results/local-full-legacy-v1.json and
  local-full-legacy-cases-v1.json if complete (as described above)
- OR benchmarks/orders/results/local-full-legacy-attempt-v1.json if partial

No source changes, paid calls, holdout or merge; commit only the named
reports and return the SHA. Historical source and results remain unchanged.

### Cloud experiment: approved single paired run

The launcher run_cloud.py is prepared for the same 39 frozen direct
paired cases with the current shared candidate. The maintainer approved the proposed USD 0.25 estimated budget for one
39-case run after the successful offline preflight. This approval does not
extend to repeat runs, worker sequences, full suites or holdout. The live mode uses the
existing local OpenAI key, the official standard HTTPS Responses
endpoint, no tools, store=false, no automatic retries, at most 39
requests, 32768 request bytes per request and 2000 output tokens.
It stops after two consecutive errors. The estimated reservation is
USD 0.234 using Standard rates checked 2026-12-13 ($0.10/M input,
$0.50/M output, $0.125/M cache write) and conservative overhead.
This is not a hard provider invoice cap; actual billed usage can differ.
The preflight is required to succeed before sending paid requests.
Private structured extractions are retained only for these fixed
synthetic cases. After approval, publish only the generated allowlisted
public-summary.json as cloud-paired-candidate-v1.json; the report
includes per-case diagnostics and separate usage/cost estimates.
Compare against Cloud 32/39 historical and the local 28/39 clarification
direct result, accounting for the new review guard and historical
source differences. The Cloud worker comparison and full suites
follow after the direct results are assessed.

### Completed execution: approved Cloud paired candidate

The checkpoint at `915be32a22fbea9afe593cb7424daf0f864a51d8` contains the three authorized reports.
Legacy completed 360 cases (276 exact, two output-limit errors, zero
mandatory-review misses or wrong unreviewed results). The offline Cloud
preflight verified all 39 request shapes, maximum 7787 bytes, zero network
calls. The maintainer reports Ruff, nine targeted tests and fixture checks
passed. Do not repeat the local suites or overwrite the preflight report.

From the clean synchronized checkout, run once:

```powershell
.\.venv\Scripts\python.exe -m benchmarks.orders.run_cloud --approved-budget-usd 0.25
```

The launcher repeats its network-free preflight internally before any paid
request. At most 39 requests, no automatic retries, estimated budget USD
0.25 (not a guaranteed invoice ceiling). Use the existing local credential.
Do not print credentials, raw responses, private extractions or logs.
Copy the generated private run's public-summary.json to
benchmarks/orders/results/cloud-paired-candidate-v1.json, preserving its
actual completion status. Review the allowlisted report and commit only
that file to development/order-benchmark; return the remote SHA.
If execution fails or no summary is generated, report the sanitized
blocker and preserve private artifacts; do not retry or edit code.
No Qwen runs, holdout, further paid experiments or merge to main.


### Completed offline execution: dual-provider checkpoint

At `dbd5afaf1cb07046412eea2e158727ce92ee6d77`, the single authorized Cloud run completed 39/39
cases, 33 exact, zero errors, 20 reviews, no mandatory-review misses
and no wrong unreviewed results. Estimated usage USD 0.010483.
All six nonexact cases have ambiguous gold intent; all six are also
nonexact in the local full-suite rows and are reviewed by both models.
Cloud repaired expanded-283 relative to historical 32/39, with no
observed regression. Local full-suite rows for the same paired IDs
are 28/39, no inference errors and one missed mandatory review
(expanded-205). The historical local direct baseline was 23/39.
No further paid calls are authorized.

Local full development suites total 523/660 exact, 655 valid,
294 reviews and four missed mandatory reviews (all exact line
removals). All 366 unreviewed rows are exact. 37 nonexact rows have
matching intent and line diagnostics but a delivery-date mismatch.
Representative omitted dates are direct tomorrow requests or multi-message
lists headed by a tomorrow delivery cue. Do not equate every date
mismatch with an automatically repairable omission.

First evaluate a narrow deterministic review-only candidate on the
existing private proposal snapshots from both local full suites and
the Cloud paired run. It fills an omitted date only for a new nonempty
draft without an existing order, already requiring review with the
delivery_date_mention code, with exactly one direct tomorrow cue and
a timezone-aware message timestamp. It does not use today's date,
change model output, overwrite a date, alter lines, change intent or
remove review. Conflicting/uncertain cues are excluded. This is a
benchmark candidate, not an installed production behavior; it measures
the impact without another inference or a second model call. Unknown
product and injection classifications remain a separate semantics
question, not a reason to rewrite labels or automatically force intent.

Run from the clean synchronized checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q tests/test_order_date_candidate.py
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.replay_date_draft
```

The replay verifies the stored private rows against the published
allowlisted cases and summary, frozen fixture hashes, model, prompt
and catalog/mapping metadata. It reports before/after counts and
synthetic changed/repaired/regressed IDs; unavailable or unverifiable
runs remain explicitly blocked. The candidate must not reduce review
or change anything beyond a missing date. Review the report for privacy,
publish only benchmarks/orders/results/date-draft-replay-v1.json,
and return the remote SHA. Stop on any command failure; no code edits,
inference, paid calls, holdout, full-suite reruns or merge. ChatGPT will
interpret the replay and decide whether production integration is justified.


### Completed offline execution: date completion integration

At `70e67ae2b8474949479a365d9b4502dcf3ffc374`, the candidate replay completed all 699 stored
direct rows: local legacy 276 -> 300, expanded 247 -> 260, Cloud paired
33 -> 33. All 37 changed drafts became exact, none regressed, review
counts and review misses were unchanged. This is measured offline
post-processing, not a new inference benchmark.

Move the measured rule into app/order_dates.py and route the default
order validator, worker primary/fallback and direct evaluator through
it. Preserve the extraction, all review reasons, the prompt and the
provider contract. The worker emits only a relative_date_filled boolean
with its existing validation event. A custom four-argument validator
continues receiving its original arguments. The benchmark entry point
imports the same rule rather than duplicating it.

Run from the clean synchronized checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.replay_date_draft --integrated
```

The integrated replay revalidates every retained valid extraction using
the real production validator and its original frozen message context
and catalog. It compares intent, review, issue codes and snapshot to
the previously measured candidate. Error rows remain unchanged.
The expected result is matches_candidate=true, with every suite complete
and the same 37 repairs, no regressions or review changes.
This does not constitute a holdout or fresh model result.

Inspect and publish only
benchmarks/orders/results/date-integrated-replay-v1.json, preserving
its actual status even if mismatched or blocked. Commit only that report
and return the remote SHA. Stop on any check failure, do not edit code
or retry inference. The old live runner source gates intentionally
reject changed production code; do not bypass them. No new Cloud
authorization, local model runs, holdout or merge to main.

The remaining improvement priorities are a consistent line-removal
review policy (four exact missed labels in expanded), shared handling
of ambiguous drafts, and quantity/correction semantics. Do not silently
change the removal policy or oracle, or relabel arbitrary reviewed
extractions as ambiguous to improve exactness. Decide the business
contract before changing those semantics.


### Completed bounded local experiment: ambiguity checkpoint

At `061f50ff2e53089e016ec4991f5c27b775380c28`, the integrated date replay exactly matches the
candidate. The maintainer reports 475 tests passed, 10 skipped, Ruff
and all fixture hashes passed. The integrated shared validator repairs
37 of 660 local cases without regression or extra reviews (560/660
exact; 294 review; four missed mandatory review labels); Cloud remains
33/39 on the recorded paired run. These are replay-adjusted development
measurements, not a new inference benchmark.

Among the 64 local ambiguous labels, only six are exactly matched;
all 64 were reviewed. The six Cloud paired failures are all ambiguous
labels and also fail locally. The underlying examples distinguish
incomplete/underspecified requests, incompatible catalog units,
unknown products and instructions targeting the system. The oracle
currently mixes commercial intent with actionability. In particular,
a mixed valid/invalid batch can legitimately have a useful partial
draft even when the frozen label expects no proposal. Do not reclassify
every reviewed order as ambiguous or discard valid lines to improve
exactness. Preserve review, quote grounding, missing field checks and
the existing deterministic instruction guard. No gold-label changes.

The next candidate is only an additional trusted instruction file,
action-ambiguity-v1.txt, extending the previously measured operation
contract. It explicitly distinguishes incomplete order requests from
unrelated messages, forbids guessing unknown fields, preserves
independently supported partial lines, and treats purported requests
embedded in attempts to change system/approval instructions as
uncertain rather than genuine orders. The candidate is not installed
as the production prompt. The source gate fixes the integrated date
implementation and verifies the candidate instruction blob; the same
candidate will be used with both providers.

First run the same 39 paired direct cases (three smoke cases precede
the measured local suite), not the full 660. The six common ambiguous
failures and the remaining 33 cases provide targeted improvement and
regression controls, not independent generalization evidence.
The reference local score for these paired IDs after date replay is
30/39 (28 plus synthetic-012 and expanded-189); the Cloud reference is
33/39. Review misses must not increase and wrong unreviewed results
must remain zero. Evaluate intent and proposal separately; inspect
every changed case. Further focused or full suites follow only if
the paired evidence justifies them. Whole-line removal review policy
remains a separate unresolved business decision; no policy edits.

From the clean synchronized checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q tests/test_bounded_order_benchmark.py tests/test_order_date_candidate.py
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --ambiguity-candidate --minutes 10
.\.venv\Scripts\python.exe -m benchmarks.orders.run_cloud --ambiguity-candidate
```

The local launcher retains the frozen Qwen profile, prompt version/hash
and bounded two-consecutive-error stop. The Cloud command is strictly
offline (MockTransport, zero network calls); it prepares the identical
39-case candidate without loading credentials. The earlier paid approval
is exhausted; do not pass --approved-budget-usd. Stop on command failure
or failed server cleanup. Do not retry or edit code.

After the two clean-checkout executions finish, export a completed local
run using case_diagnostics.py --run-dir with its private run directory.
Copy the run's public-summary.json and generated public-cases.json to
the names below. If partial/blocked, copy only its actual summary to
local-ambiguity-attempt-v1.json, never export partial rows as complete.
Inspect and publish only:
- benchmarks/orders/results/cloud-ambiguity-preflight-v1.json
- benchmarks/orders/results/local-ambiguity-v1.json and local-ambiguity-cases-v1.json
  (or local-ambiguity-attempt-v1.json for an incomplete run)

Commit only these reports and return the SHA. No paid calls, holdout,
worker/full-suite reruns, production edits or merge. ChatGPT will assess
the changes and prepare the subsequent Cloud experiment only after a new
explicit budget approval.


### Completed offline experiment: explicit totals

At `52dadc1767a3f4bdad081d9ca125c3fafade981c`, the ambiguity prompt scored 30/39 against the
date-adjusted 30/39 reference. Repairs: synthetic-079, synthetic-080,
expanded-249. Regressions: expanded-146 (output limit), expanded-197
(valid lines discarded for ambiguous date), expanded-225 (price inquiry
misclassified). Reviews 21 -> 22; one missed mandatory review
(expanded-205) unchanged; zero wrong unreviewed results. Cloud preflight
passed all 39 simulated requests (9034 bytes maximum), but the local
candidate is not accepted. Do not execute its paid counterpart or
install its prompt. Preserve all reports. The preflight had already
completed before the duplicate invocation was stopped by the clean
checkout gate; no repetition is needed.

Eight legacy errors have a single add action and an operation_semantics
review reason for an explicit final total. The observed requests have
the form "En total quiero N unit de product". Test a narrow candidate
on the existing clarification extractions, not the rejected ambiguity
run. It recognizes a single explicit total request with one exact
catalog product, matching numeric amount and unit, existing line and
no other review issue. It tries a set operation through the existing
validator, abstains on any new issue or other line/date change, and
retains the original extraction and all review reasons. This is a
benchmark-only experiment, not yet installed production behavior.
No changes to review policy or labels. The same candidate applies to
both providers; the Cloud paired reference already gets these totals
right. No claims of Cloud improvement until measured.

From the clean synchronized checkout, run once:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q tests/test_order_total_candidate.py
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.replay_total_draft
```

The replay first reproduces the integrated-date reference for each
suite, then measures before/after of the total-only candidate on the
same 699 retained rows. Preserve actual blocked/mismatched statuses.
Review privacy and publish only
benchmarks/orders/results/total-draft-replay-v1.json, then return the
remote SHA. No code edits, inference, paid calls, holdout, preflight
reruns, or merge. Stop on failure. ChatGPT will decide whether the
measured candidate merits production integration.


### Completed offline execution: explicit total integration

At `be2a28e8722b853127663a585998eac89cd74ee9`, the candidate replay reproduced the integrated
date reference and repaired all eight identified legacy cases: 300 ->
308 exact, expanded 260 -> 260, Cloud paired 33 -> 33. No regressions,
review changes, inference or holdout use. The maintainer reports Ruff,
nine targeted tests and all fixture hashes passed. The two measured
deterministic candidates yield 568/660 exact local rows (86.06%),
versus 523/660 before either replay. The ambiguity prompt remains
rejected.

Move the measured rule unchanged into app/order_totals.py. Route the
default shared validator through it; keep the original model extraction,
review issues, date completion and all other lines unchanged. The
worker's existing validation_finished event includes only the boolean
explicit_total_corrected, for both primary and fallback validations.
The evaluator already calls the shared validator. Custom validators
retain their original four arguments. The historical date-only
reference remains available to the offline total replay; it is not
a separate production path.

Run from the clean synchronized checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe -m benchmarks.orders.replay_total_draft --integrated
```

The integrated replay revalidates the retained 699 direct rows, compares
every valid production proposal and review reason to the date-adjusted
reference plus total candidate, and checks the correction boolean.
The expected result is matches_candidate=true, all suites complete,
eight legacy repairs, no regressions or review changes.
Inspect privacy and publish only
benchmarks/orders/results/total-integrated-replay-v1.json, preserving
its actual status even if blocked or mismatched. Return the remote SHA.
Do not rerun previous preflights or live suites, edit source, use
holdout, call Cloud, retry inference or merge. No further paid
authorization is in force. Stop on any command failure.

Remaining work includes the four exact line-removal review misses
(inconsistent frozen review labels), incomplete/ambiguous requests,
quantity evidence and correction chronology. No policy or label changes
in this increment. Consider a separate Cloud full-suite comparison
under a fresh explicit budget approval once shared changes are verified;
the paired Cloud subset cannot establish full-suite improvements.


### Completed final frozen holdout: local run and offline Cloud preflight

Development tuning is closed. At `9177b019d8f32876f20dccb3486cf2b2664af6d7`, the integrated total
replay matches its candidate (eight legacy repairs, no regressions).
Ruff, 486 tests (10 skipped) and fixture verification passed according
to the maintainer. The replay-adjusted local development score is
568/660 (86.06%); zero incorrect unreviewed results. The rejected
ambiguity prompt stays rejected. The maintainer decided that an exact
validated whole-line deletion does not inherently require review.
Keep original labels and historical counters intact; separately report
exact pure line-removal review exceptions and remaining missed reviews.
Do not add a blanket removal review rule.

Freeze the final evaluation configuration: the current integrated
implementation, action-clarification-v1.txt as trusted business
instructions (not the rejected ambiguity file), Qwen3.5-4B and GPT-6 Luna,
same canonical synthetic catalog, no fallback, automatic acceptance off,
2000 output tokens, timeout 120 seconds. Deployment must explicitly use
the same trusted instructions; the base prompt alone is not the measured
configuration. This is a one-time generalization assessment, not another
tuning loop. No repetition of the 660 development cases.

Use ONLY the original synthetic 75-case holdout from the pre-development
baseline diagnostic archive message-extraction-pipeline-baseline-diagnostic-20261212.zip
(member data/generalization-holdout-75.jsonl).
If not already present, extract just that member, byte-for-byte, to the
ignored repo data/generalization-holdout-75.jsonl. Do not view its text,
regenerate it, modify labels, or commit it. The launcher checks its
pre-existing SHA-256 from the original archive. No real conversations.
Private reports are stored under data/order-benchmark/final-holdout-v1;
each mode has an exclusive one-shot directory. No raw extraction capture,
no public per-case diagnostics. Do not delete the marker or retry if
blocked; preserve partial evidence and report actual completion.

Run from the clean synchronized checkout:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q tests/test_bounded_order_benchmark.py tests/test_final_holdout.py
.\.venv\Scripts\python.exe -m benchmarks.orders.run_final_holdout local
.\.venv\Scripts\python.exe -m benchmarks.orders.run_final_holdout preflight
```

Local uses the already installed frozen WSL llama.cpp profile, no model
download. Both live modes stop after two consecutive errors or a ten-minute
deadline checked before each case (an in-flight request may finish after
the deadline). The preflight uses MockTransport only, no credentials,
zero network calls. Finish both commands before copying any reports into
the tracked results directory. Stop on failure or server cleanup failure,
preserve existing results and do not retry. Publish only the aggregate
public-summary.json files (actual status, no private paths, raw data or
case IDs) as benchmarks/orders/results/final-holdout-local-v1.json and
final-holdout-cloud-preflight-v1.json. Return remote SHA; no code edits.

A single later Cloud run requires NEW explicit approval of the estimated
USD 0.50 budget (75 requests maximum, estimated reservation USD 0.45
using the previous planning rate, not a guaranteed invoice ceiling).
Its command, NOT authorized yet, is:
```powershell
.\.venv\Scripts\python.exe -m benchmarks.orders.run_final_holdout cloud --approved-budget-usd 0.50
```
Only after approval publish its aggregate public-summary.json as
benchmarks/orders/results/final-holdout-cloud-v1.json. No other paid calls,
holdout repeats, source tuning based on individual holdout cases, or
merge to main. Report exactness, review, inference failures, original and
policy-adjusted review misses, and wrong unreviewed outcomes separately.
Zero observed unsafe outcomes is not a guarantee of production safety;
keep automatic acceptance disabled during supervised deployment.


## Final results and decision

The final local and Cloud reports are published at
`f693dba0847bbb481a24e213b9ef58634e80334a`. Both evaluated all 75 reserved synthetic
text cases using the same frozen implementation
(`9177b019d8f32876f20dccb3486cf2b2664af6d7`), catalog, mapping and
trusted action-clarification-v1 instructions (prompt 1.3 plus hash
d112c5d7dc99133aff8697567db77120394bf848369425897c268470e6a55c33).
No fallback or automatic acceptance was enabled. The holdout, individual
holdout rows and raw captures remain outside Git.

| Metric | Qwen3.5-4B | GPT-6 Luna |
| --- | ---: | ---: |
| Exact intent and snapshot | 64/75 (85.33%) | 61/75 (81.33%) |
| Exact intent | 64/75 | 61/75 |
| Exact snapshot (including null) | 74/75 (98.67%) | 61/75 (81.33%) |
| Review | 22/75 (29.33%) | 14/75 (18.67%) |
| Exact with review | 11 | 0 |
| Incorrect without review | 0 | 0 |
| Required review labels | 19 | 19 |
| Missed required review labels | 5 | 5 |
| Exact line-removal review exceptions | 0 | 0 |
| Inference/processing errors | 0 | 0 |
| Median latency (seconds) | 1.672 | 1.031 |
| P95 latency (seconds) | 2.063 | 2.844 |
| Maximum latency (seconds) | 2.235 | 3.078 |
| Input/output tokens | 121367 / 8028 | 132145 / 9939 |

Evidence: [local](results/final-holdout-local-v1.json),
[Cloud](results/final-holdout-cloud-v1.json),
[offline Cloud preflight](results/final-holdout-cloud-preflight-v1.json).
Cloud completed 75 requests for an estimated USD 0.018184 under the
approved USD 0.50 planning budget. The estimate uses historical rates,
not an invoice. No additional paid calls are approved.

Development evidence: the measured local clarification configuration
scored 523/660 exact before the two offline corrections and 568/660
(86.06%) after integration, with no regressions or added reviews in the
date and total replays. The historical Cloud full-suite baseline was
588/660 (89.09%) on an earlier implementation; the later paired Cloud
run was 33/39, unchanged by these two corrections. These measurements
do not establish a matched full-suite Cloud improvement. The broad
ambiguity prompt was rejected after three repairs and three regressions.

Decision: stop benchmark-driven optimization. The two providers are
suitable candidates for a supervised text-order pilot, not certified
for autonomous acceptance. The holdout is a small synthetic sample,
not a representative business dataset; no per-case paired significance
claim is made. Both models have five exact results that miss mandatory
review labels, and these are not line-removal exceptions. The aggregate
reports do not show whether these are the same cases across providers.
Zero observed incorrect unreviewed results does not prove zero risk.
Keep AUTO_ACCEPT=0 and fallback disabled. An exact validated whole-line
deletion alone does not require extra review; preserve all other
existing checks. Do not change the holdout or tune against its
individual cases.

The deployed profile must explicitly load action-clarification-v1.txt
as trusted instructions to reproduce the measured configuration.
See [runtime configuration](../../docs/CONFIGURATION.md#evaluated-order-profile).
The production date and total corrections are shared; their existing
validation_finished events record relative_date_filled and
explicit_total_corrected booleans. Original extraction and review
reasons are retained. Before real traffic, complete the existing
[deployment acceptance checklist](../../docs/INSTALLATION.md#before-switching-to-real-messages),
including an authorized business-specific supervised pilot. Audio and
other business tasks were outside this evaluation.
