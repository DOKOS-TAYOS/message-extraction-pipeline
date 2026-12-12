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

## Current increment: explicit unit aliases

Production change is restricted to `app/domain.py`: recognize
`docena/docenas` and `lata/latas` as the same units. Preserve the catalog
unit in the final snapshot. Do not convert dozen to units, weight to
volume, or relax numeric evidence. The prompt, model, other validation rules
and provider stay unchanged.

Archived Cloud rows associated with `incompatible_unit` and a missing
expected dozen/can line: expanded-021, 035, 052, 063, 103, 186, 262,
283, 288. This is diagnostic evidence, not proof that all nine errors are
fixed: the archived evaluator does not retain the raw extraction operations.
They form a nine-case focus suite copied verbatim from the frozen expanded
dataset. One overlaps with the existing paired set (expanded-283); do not
pool or count the focus suite as an independent accuracy sample.

The case diagnostic exporter publishes only frozen case IDs, allowlisted
intent/review/error flags and issue codes, known synthetic SKU mismatch sets
and a date-match flag. It verifies case order, labels and aggregate counts.
Raw reports, quantities, dates, messages, model evidence, free-text errors,
server logs, credentials, machine paths and temporary databases stay private.

## Next local execution

Use the original clean Windows/WSL checkout, existing virtual environment,
GGUF, llama.cpp build and 44-product catalog. No model downloads, no Cloud
calls, no holdout, no changes to source or fixtures during the run.

1. Run regression checks and confirm a clean checkout before inference:

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q tests/test_order_unit_aliases.py tests/test_order_case_diagnostics.py tests/test_orders.py tests/test_order_safety.py
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
   ```

   Also run the project's Ruff checks without modifying the candidate.
   If a check fails, report it; do not redesign or silently fix the code.
2. Recover safe per-case diagnostics from the already completed local
   baseline, without inference:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/case_diagnostics.py --baseline
   ```

   The script finds the ignored run whose summary matches the committed
   baseline. If it cannot find it, use `--run-dir` with that original run
   directory, or report its absence; do not rerun the baseline solely to
   recreate lost data. The output is `public-cases.json` in the private run
   directory. Inspect it and copy it as
   `benchmarks/orders/results/local-cases-v2.json`. If already generated,
   reuse only after checking it rather than overwriting evidence.
3. Run only the unit-alias candidate (30-minute maximum after preflight):

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/run_local.py --unit-alias-candidate --minutes 30
   ```

   Preflight checks all fixture hashes, the frozen catalog, GGUF, build,
   clean checkout and exact production diff. The approved profile uses
   `-np 1 --jinja --no-mmproj --reasoning-budget 0 --no-webui`,
   temperature 0, context 16384, 99 GPU layers, 4 threads, 2,000 output
   tokens and 120 s request timeout. Use the same binary and model; the
   runner may accept the original WSL paths via `--distribution`,
   `--server` or `--gguf` if needed. No listener may already occupy
   port 8080. Only the full-profile smoke is needed now. It must return
   three valid responses before the 39 paired direct cases, 9 worker turns
   and 9 focus cases are attempted. Record failures, do not change the
   profile to obtain a better result. The runner supervises its own server
   and reports closure; shutdown may take additional seconds.
4. For a completed candidate, use the printed private run directory:

   ```powershell
   .\.venv\Scripts\python.exe benchmarks/orders/case_diagnostics.py --run-dir <candidate-run-directory>
   ```

   After inspecting the allowlisted outputs, copy its `public-summary.json`
   to `benchmarks/orders/results/local-unit-alias-v1.json` and
   `public-cases.json` to `benchmarks/orders/results/local-unit-alias-cases-v1.json`.
   If blocked, publish only a safe summary of the blocker and completed
   stage counters, not a purported complete comparison. Add only these
   result files explicitly; commit and push to this development branch.
   Verify the server is stopped and the checkout is clean. No merge to main.

## Next decision gates

- Compare per-case paired outcomes, mandatory review misses and wrong
  proposals without review; no safety claim is based on accuracy alone.
  Investigate concrete omissions, unsupported quantities, action semantics,
  cancellation and date evidence using the safe case IDs.
- The unit-alias candidate must preserve explicit numeric grounding and
  incompatible-unit rejection. Do not change the oracle to match predictions.
- After resolving concrete validator defects, evaluate compact provider-specific
  structured inference adapted from Marketing Web Analytics. Add calls only
  if matched accuracy, safety and latency justify them.
- Full Cloud/local evaluation and independent private holdout come later
  after the design is fixed. Any new paid API run requires approval.

This is an experimental development branch, not a production release.
The full repository suite and live candidate have not yet been verified.
