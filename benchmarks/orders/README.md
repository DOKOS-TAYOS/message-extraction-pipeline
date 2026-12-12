# Order extraction benchmark: development checkpoint

## Current state (2026-12-12)

This branch is the coordination surface for the text-only order benchmark. It adds
evaluation fixtures and utilities only: production code, prompt 1.3, provider,
validator, audio and other business modules remain unchanged. The source baseline
is `3cb999071ff8dbebeb43d3e6a80719884e6eaf7a`. Future modules are separate installations with a fixed
business task per input channel; no cross-domain intent router is planned.

The original 720-call Cloud experiment is complete. Its estimated cost was
USD 0.185432 (not a billing receipt). The initial local Qwen3.5-4B Q4_K_M run
produced zero valid predictions in 16 legacy attempts, median 21.8 s, with a
2,000-token output cap reached. This is an inference failure, not a measured
semantic accuracy. The server was stopped. No audio or 75-case holdout was used.

The 21 oracle corrections were made offline against the source text, full
synthetic catalog and current review contract. `label-changes.json` preserves
before/after labels and reasons; the full v2 fixtures preserve the original
messages, contexts, IDs and membership. All seven JSONL files match the archived
v2 files byte-for-byte; see `dataset-hashes.json`. These are generated synthetic
examples, including explicitly artificial privacy probes, not customer data.
The full holdout and its generator are not published.

| Dataset | Cloud original exact | Cloud rescored v2 exact |
| --- | ---: | ---: |
| Legacy | 328/360 | 329/360 |
| Expanded | 249/300 | 259/300 |
| Paired legacy | 13/16 | 13/16 |
| Paired expanded | — | 19/23 |
| Paired direct total | — | 32/39 |
| Paired worker | 9/9 | 9/9 |

The two direct suites have zero recorded wrong proposals passing validation
and zero mandatory review misses after the oracle corrections, not a proof of
safety. The worker applies fixed gold snapshots via simulated manual approval or
correction; its result is not autonomous multi-turn accuracy. The template-based
datasets are correlated, not representative independent samples of customers.
Original raw logs, archived Cloud predictions and machine-specific configuration
remain private and outside version control (see docs/EVALUATION.md).

## Next action: run the local diagnostic

From a clean checkout of this branch on the original Windows/WSL machine with
the existing repository virtual environment:

```powershell
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --check-fixtures
.\.venv\Scripts\python.exe benchmarks/orders/run_local.py --minutes 30
```

The runner regenerates the 44-product demo workbook in an ignored directory
and verifies the catalog's cell-content SHA-256, all fixture hashes, unchanged
production code relative to the reference, the GGUF hash and llama.cpp commit.
The workbook is regenerated rather than publishing an XLSX; its container-byte
hash can differ because of metadata. Default paths are resolved inside WSL
without a username; use `--distribution`, `--server` or `--gguf` only if
necessary to find the original binary/model. Do not download or change models.
The server must be stopped before the test; no existing listener is reused.

The first smoke run adds only `--reasoning-budget 0` to the original profile.
The second smoke uses the complete Marketing Web Analytics launch profile:
`-np 1 --jinja --no-mmproj --reasoning-budget 0 --no-webui`.
Both retain temperature 0, 16,384 context, 99 GPU layers, four threads,
2,000 output tokens and 120 s request timeout. The full profile must produce
three valid predictions before the same 16 legacy + 23 expanded direct cases
and three worker sequences (nine turns) are attempted. No fallback or automatic
acceptance, no Cloud requests, no prompt or business logic change. The 30-minute
limit includes supervised server startup and inference after preflight; shutdown
can take additional seconds. The existing evaluator's `--allow-paid-api` flag is
syntactically required even for local use; this runner explicitly pins loopback
and empty API keys. If blocked, report the exact stage; do not silently change
token cap, provider, or schema.

The runner writes private results under ignored `data/order-benchmark/<run>/`.
Keep server logs, raw responses, per-case reports, temporary databases, paths,
credentials and local configuration off GitHub. Review the generated
`public-summary.json` (aggregate counters, fixed profile, source/benchmark
commits, status and shutdown check). Only after inspecting it for sensitive
content, copy it to `benchmarks/orders/results/local-diagnostic-v2.json`,
commit it to this branch, and report the commit SHA. If preflight fails before
creating a summary, record only the sanitized blocker in the result file.
No merge to main, no new Cloud calls. For deeper diagnostics, share only
purpose-selected sanitized information privately as needed.

## Roadmap / decision gates

1. **Current:** validate the local inference profile without changing production.
   A smoke success is availability, not generalization. Compare only identical
   paired cases against the Cloud v2 results.
2. Fix deterministic unit normalization (`docena/docenas`, `lata/latas`) with
   regression tests; inspect quantity evidence, product matching and corrections.
   Record each intervention separately and keep the original oracle/metrics.
3. Evaluate provider-specific limits and compact structured inference adapted
   from Marketing Web Analytics. Do not introduce multiple calls by default:
   justify any split with paired accuracy, review and latency evidence.
4. Re-run both models on frozen suites; distinguish exactness, valid-response
   coverage, required review and unsafe proposals. Only after design is frozen
   use the independent private holdout. Keep human approval enabled.

Local runner is adapted from the archived diagnostic overlay; live Windows/WSL
inference and shutdown are not yet verified on this branch. Do not interpret
this checkpoint as a release or a validated production improvement.
