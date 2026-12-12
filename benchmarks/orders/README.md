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

## Current increment: observation before optimization

Keep prompt 1.3, the same schema, deterministic proposal calculation and
provider profile. Do not start a prompt or schema redesign yet.

Existing runtime observability is already adequate as a foundation:
`app/flow.py` retains up to 4000 job/attempt events, `app/observability.py`
holds bounded telemetry, and SQLite keeps job context, masked extraction,
proposal and audit decisions. The pipeline emits actual observed phases.
No new tracing backend, dependency, UI, database or extra model call is needed.

Remaining diagnostic gaps:
- Runtime validation traces had only issue counts; use the existing
  evaluation issue-code mapping in both the worker and evaluator. Codes
  describe the validation step, not every subsequent operator or storage gate.
- Local/chat adapters previously collapsed output-limit and refused
  responses into a generic ValueError. Preserve safe codes for output limit,
  refusal, incomplete responses, invalid JSON and schema validation. Unknown
  failures retain the existing generic classification. Retry policy is unchanged.
- Direct evaluation kept final proposals but not the structured extraction.
  For the frozen local synthetic fixtures only, opt in to capture the exact
  post-restoration Extraction in the private ignored report, with the last
  observed pipeline phase and safe failure code. This permits replay of
  `propose` against the original fixture without another model call.
  The synthetic worker report captures its existing masked stored extraction
  and observed phases; masked evidence is not guaranteed replayable.
- Public case reports add only ordered action enums, date presence, ambiguity
  count, last phase and allowlisted failure code. Do not publish the captured
  extraction, free text, actual quantities, dates, raw provider bodies or
  evidence. The ordinary evaluator does not retain extraction text by default.

Known failures to investigate after capture:
initial-order operations rejected as invalid (expanded-283, worker-03-turn-1),
full cancellation returning no proposal (synthetic-013, expanded-206),
removal classified as non-order (synthetic-009, expanded-148),
and incorrect absolute total (worker-01-turn-3). Separate observed model
output, validator outcome and oracle quality before choosing an intervention.
The prior reports do not establish the exact raw operations in those cases.

## Next local execution

Use the original clean Windows/WSL checkout, existing environment and
frozen synthetic catalog/model. No model downloads, Cloud calls, holdout,
source edits or fixture changes during the run.

1. Run the existing targeted tests and observability checks:

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q tests/test_order_observability.py tests/test_evaluation_report.py tests/test_flow.py tests/test_native_providers.py tests/test_order_semantic_review.py tests/test_order_unit_aliases.py tests/test_order_case_diagnostics.py tests/test_orders.py tests/test_order_safety.py
   .\.venv\Scripts\python.exe -m ruff check .
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
   ```

   If a check fails, report it and stop; do not silently fix code.
2. Run the single observability candidate under the established 30-minute cap:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --observability-candidate --minutes 30
   ```

   Preflight verifies frozen fixtures, catalog, GGUF, build and exact source
   blobs relative to the review-guard revision. Same full Marketing profile,
   temperature 0, context 16384, 99 GPU layers, 4 threads, 2,000 output tokens,
   timeout 120 s. Run smoke, 39 paired direct cases, nine worker turns and
   nine overlapping alias-focus cases. Keep automatic acceptance disabled.
3. Export only the allowlisted report using the printed private run directory:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/case_diagnostics.py --run-dir <candidate-run-directory>
   ```

   Inspect the outputs and commit only `public-summary.json` as
   `benchmarks/orders/results/local-observability-v1.json` and
   `public-cases.json` as
   `benchmarks/orders/results/local-observability-cases-v1.json`.
   Keep the private run directory available locally for subsequent replay.
   If blocked, record only a sanitized blocker and completed counters.
   Verify shutdown, clean checkout and remote commit; do not merge to main.

## Next decision gates

Compare paired per-case results with review guard v1; instrumentation should
not intentionally change outcomes. Inspect exact structured extractions on
synthetic cases locally if the safe trace cannot settle attribution.
Prioritize observed causes rather than accumulating heuristics. Consider a
compact prompt or smaller schema only when evidence warrants it. Keep
the original fixtures and holdout unchanged. Evaluate broader Cloud/local
coverage only after an intervention is chosen and frozen. New paid API runs
require approval. This branch is experimental, not a production release.
