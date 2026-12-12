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

## Current increment: action-contract clarification

Test only [action-clarification-v1.txt](action-clarification-v1.txt) using
the existing trusted TASK_INSTRUCTIONS_FILE configuration. No application,
schema, validation, catalog, fixture or provider changes. The additional
instructions reinforce creation, modification, removal and cancellation
semantics, without changing the existing prompt or safety rules. Do not tune
dates or ambiguity policy in this increment. This is an experiment on the
development sample, not a production prompt change or independent validation.

## Next local execution

Use the original clean Windows/WSL checkout, existing environment and
frozen synthetic catalog/model. No downloads, Cloud calls, holdout,
source edits or fixture changes during the run.

1. Check Ruff and fixture hashes (the application source is unchanged from
   the 140-test checkpoint):

   ```powershell
   .\.venv\Scripts\python.exe -m ruff check .
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
   ```

2. Run one clarification candidate within 30 minutes:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --clarification-candidate --minutes 30
   ```

   The runner verifies the same source blobs, model, build, fixtures and
   catalog as the observability run. It sets only the additional instructions,
   checks their effective content and records the prompt version hash.
   Same full Marketing llama.cpp profile, context 16384, temperature 0,
   output cap 2000, timeout 120 s. Smoke, 39 direct, nine worker and nine
   overlapping focus cases. Keep automatic acceptance disabled.
3. Export with the existing case_diagnostics.py --run-dir command using the
   printed private run directory. Inspect and commit only public-summary.json
   as benchmarks/orders/results/local-clarification-v1.json and
   public-cases.json as benchmarks/orders/results/local-clarification-cases-v1.json.
   Keep the private reports locally. If blocked, record only a sanitized
   blocker and completed counters. Verify shutdown and clean checkout.
   No merge to main.

## Decision gate

Compare each case against observability v1, not just totals. Assess repaired
and regressed cases, mandatory review, wrong unreviewed outcomes, review
burden, latency and token cost. Prefer the smaller intervention that solves
the demonstrated defect. If the clarification fails, inspect the retained
private extractions before adding logic. No new architecture or heuristics
without evidence. Broader evaluation and the independent private holdout
come after freezing the design. Paid calls require approval.
