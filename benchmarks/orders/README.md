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

## Current increment: review-only semantic guards

The three observed mandatory-review omissions are synthetic-012,
expanded-189 and expanded-197 (two explicit relative-date requests and an
ambiguous numeric date). The three incorrect outcomes without review are
synthetic-012, expanded-189 and worker-01-turn-3 (explicit absolute total for
an existing line but wrong final quantity). Counters overlap.

Add narrow source-grounded checks in `app/order_review.py`, called from the
shared `propose` validator, without changing prompt 1.3, the provider, schema,
output cap, candidate catalog, gold labels or proposed order calculation:

- Recognized relative or ambiguous delivery requests require review even
  when the model omits the date or repeats the current date.
- Explicit ISO delivery dates introduced by "para" require review if omitted
  or contradicted.
- For existing-order modifications, an explicit "en total" in the operation
  evidence (or source of a single-operation batch) conflicts with an action
  other than set; require review, never silently change the action or amount.

These are deliberately bounded heuristics, not a Spanish date parser or a
complete semantic validator. They do not prove that the extraction is correct
and do not resolve omissions classified as non-order. Existing review rules
remain in force. New diagnostic codes: `delivery_date_mention` and
`operation_semantics`. Intended effect is fewer unreviewed wrong outcomes,
not higher exact-match accuracy; measure any additional review burden.
The exact helper passed 13 isolated checks in the ChatGPT execution
environment; the repository-level integration tests and live candidate still
need verification.

## Next local execution

Use the original clean Windows/WSL checkout, existing virtual environment,
GGUF, llama.cpp build and 44-product catalog. No model downloads, no Cloud
calls, no holdout, no changes to source or fixtures during the run.

1. Run regression checks and confirm a clean checkout before inference:

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q tests/test_order_semantic_review.py tests/test_order_unit_aliases.py tests/test_order_case_diagnostics.py tests/test_orders.py tests/test_order_safety.py
   .\.venv\Scripts\python.exe -m ruff check .
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
   ```

   If a check fails, report it and stop; do not redesign or silently fix the code.
   The baseline and alias case diagnostics already exist; do not rerun them.
2. Run only the review-guard candidate (30-minute maximum after preflight):

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --review-guard-candidate --minutes 30
   ```

   Preflight verifies frozen fixture and catalog hashes, GGUF, build,
   clean checkout and exact source blobs relative to the measured alias
   revision. The same full Marketing profile is used: `-np 1 --jinja
   --no-mmproj --reasoning-budget 0 --no-webui`, temperature 0, context
   16384, 99 GPU layers, 4 threads, 2,000 output tokens and 120 s timeout.
   The three smoke predictions must be valid; then the same 39 paired
   direct cases, nine worker turns and nine alias-focus cases run. Do not
   change the profile to obtain a better result. The runner supervises its
   own server, which must be closed afterward.
3. For a completed candidate, use the printed private run directory:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/case_diagnostics.py --run-dir <candidate-run-directory>
   ```

   Inspect the allowlisted outputs, copy `public-summary.json` to
   `benchmarks/orders/results/local-review-guard-v1.json` and
   `public-cases.json` to
   `benchmarks/orders/results/local-review-guard-cases-v1.json`.
   If blocked, record only a safe summary of the blocker and completed
   stage counters, not a purported complete comparison. Add only the result
   files explicitly; commit and push to this development branch.
   Verify the server is stopped and the checkout is clean. No merge to main.

The case exporter verifies frozen labels, stage membership and aggregate
counters, and emits only fixed identifiers, allowlisted flags and issue
codes, known synthetic SKU mismatches and date-match flags. Do not publish
raw reports, quantities, dates, source messages, model evidence, free-text
errors, server logs, credentials, machine paths or temporary databases.

## Next decision gates

- Compare per-case paired safety metrics and additional reviews; confirm
  the new guards catch the three review omissions and the three wrong
  unreviewed outcomes if the extraction stays unchanged.
- Improve local structured inference by clarifying initial add versus set,
  full versus partial cancellation, modification of existing orders and
  date extraction. Evaluate a compact provider-specific prompt/schema
  separately from this review-only increment; keep the trusted validation
  path, masking, current snapshot and evidence intact.
- Only after the design is fixed, perform broader Cloud/local evaluation
  and independent private holdout. New paid API runs require approval.
- Keep automatic acceptance disabled. This is an experimental development
  branch; the full repository suite and live candidate have not yet been
  verified.
