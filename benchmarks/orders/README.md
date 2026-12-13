# Order extraction benchmark: development checkpoint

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

### Next step: offline runtime diagnosis

Do not start llama.cpp or rerun any inference yet. Inspect the two retained
private full-suite run directories (the published expanded summary identifies
one, the legacy timeout summary identifies the other) and their existing
server.log, evaluator log, metadata, completed JSONL rows and supervisor
summary. Preserve all originals. Verify the partial rows match the frozen
fixture order and metadata, report valid/error counts, latency distribution
and consecutive timeout positions, and distinguish server startup time,
request execution and cleanup where the recorded evidence allows. Correlate
the onset of latency or errors with server-log events: prompt processing,
token generation, slot state, HTTP completion, CUDA/WSL errors or process
shutdown. If accessible without changes, check existing Windows/WSL event
records for the actual run interval (sleep/resume, GPU driver reset, resource
pressure). Distinguish evidence recorded during the run from current machine
state. Confirm no owned server remains. Do not stop unrelated processes,
change drivers, restart WSL, alter runtime flags, increase timeouts or
modify the repository source. Do not inspect the holdout or call Cloud.

Return a short sanitized diagnosis in the conversation with observed
counts/timings, first failing case ID if known, evidence-backed cause or
explicit uncertainty, and whether a fresh bounded probe is justified.
Do not publish raw logs, message/evidence text, actual quantities, local
paths or machine identifiers. No new result files or remote commit are
required for this diagnostic. The earlier full-run commands are retained
for reproducibility, not authorization to repeat them now. Wait for the
diagnostic decision before restarting the full legacy suite.

Keep automatic acceptance disabled. Freeze the prompt and validation
pending runtime diagnosis and complete legacy measurement. A holdout
evaluation remains reserved for a final frozen design.
