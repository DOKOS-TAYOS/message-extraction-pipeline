# Evaluate AI accuracy and cost

Start here after the offline demo and before connecting real WhatsApp traffic. The benchmark calls a model on labeled examples; it does not simulate the full operator workflow.

## 1. Prepare the examples

`scripts/evaluate.py` performs real, paid API calls and prints aggregate counts and can optionally write a detailed local report. Use an approved de-identified dataset; the evaluator expects text already cleaned of any personal data. It uses the same masking and model adapters as the application; nevertheless free text may contain personal data. Test independently of live orders. Never commit real conversations.

Each JSONL line represents a chronological message batch (timezone-aware ISO timestamps), prior open order or `null`, and expected intent and consolidated order proposal or `null`. An expected complete cancellation is an order with empty `lines`. Sample using the demo catalog:

```json
{"messages":[{"date":"2026-11-26T10:00:00+01:00","text":"Ponme 3 kg de tomate pera para mañana"}],"current":null,"expected_intent":"new","expected_order":{"lines":[{"sku":"P001","quantity":"3","unit":"kg"}],"delivery_date":"2026-11-27"}}
```

## 2. Run one model

Generate the demo workbook first with `python -m scripts.demo` (stop it once generated), or use the actual approved catalog. For example, on Linux after setting the API key securely in the environment:

```sh
DATA_DIR=demo-data python -m scripts.evaluate approved_cases.jsonl --model gpt-6-luna --allow-paid-api
```

## 3. Interpret the results

Repeat for the alternative model and compare `detected_order_cases / order_cases`, `false_order_intents`, `exact / cases`, `review / cases`, and `unsafe_without_review / cases`, tokens and latency. The latter estimates errors that would pass these deterministic gates; it is not a formal error bound. Cases with API errors count as review and not exact. This evaluates one model at a time, not the full webhook, worker or fallback. The fallback remains disabled until evaluation. The first live synthetic benchmark is recorded below.


| Counter | Meaning |
| --- | --- |
| `exact` | Intent and final order both match the label |
| `review` | Validator asks for manual review or the API failed |
| `unsafe_without_review` | Wrong result that would pass the deterministic gate |
| `errors` | API or processing failures |
| `input_tokens`, `output_tokens` | Reported usage, excluding some failed requests |

The current gate deliberately sends non-ISO new dates (including relative expressions), written quantities and ambiguous thousands/decimal separators to review even if the model proposal is correct. Evaluate exact match separately from automatic acceptance. A change in review rate is expected when switching from prompt 1.1 to 1.2. Run evaluations only with approved data and billing.

## 4. Reproducible synthetic baseline

From the repository root, with the virtual environment active:

```sh
python -m scripts.generate_benchmark synthetic_cases.jsonl
```

The generator creates 360 deterministic, labeled cases in 16 categories, using
only the four demo products. It refuses to overwrite an existing dataset and
makes no API calls. Generate the demo catalog with `scripts.demo.create_examples`
or use the existing synthetic catalog. Keep evaluation files separate from
live order data. The generator's templates share patterns: this is a functional
benchmark, not an independent statistical sample of real customer messages.

Use the same file, catalog and review limits for each model. On PowerShell,
set the API key securely as described in [the local trial guide](LOCAL_WHATSAPP_DEMO.md), set `DATA_DIR`
to the synthetic data directory, then run:

```powershell
python -m scripts.evaluate synthetic_cases.jsonl --model gpt-6-luna --allow-paid-api
```

The optional `expected_review: true` label indicates a case that should require
manual review even if the extracted order is correct. `required_review_cases`
counts these labels and `missed_required_reviews` counts cases that bypass the
deterministic review gate. API failures require review and are counted separately.
For ambiguous cases, a conservative partial proposal can be useful even when
it fails exact match; inspect review safety and extraction accuracy separately.

Run the generator and offline tests freely; the evaluator deliberately requires
explicit consent for paid requests. The demo results do not establish model
accuracy, latency distributions or commercial acceptance thresholds. Add a
separate, independently labeled and authorized de-identified business dataset
before considering automatic acceptance.

## 5. Detailed diagnostic run

Use the existing dataset, unchanged catalog and review limits. From the
activated PowerShell session with the approved API key already configured:

```powershell
$cases = Join-Path $env:DATA_DIR "synthetic-cases-360.jsonl"
$report = Join-Path $env:DATA_DIR ("evaluation-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
python -m scripts.evaluate $cases --model gpt-6-luna --allow-paid-api --report-dir $report
```

The report directory must be new. It contains `metadata.json` (model, provider,
prompt version and input file SHA-256 hashes), `cases.jsonl` (one flushed record
per evaluated case) and `summary.json` (written on successful completion).
The output preserves the existing aggregate counters and adds per-category
counts, separate intent/order matches, a confusion matrix, review reason codes,
and nearest-rank per-case latency percentiles. An error is assigned to the
inference or validation stage; exception bodies are not saved. On interruption,
the JSONL may contain completed cases but no final summary. No resume or
automatic retry is performed. Use a new report directory for a new run.

For the frozen local synthetic benchmark only, the opt-in `--capture-synthetic-extractions` flag records the structured extraction before validation in the private ignored report and the last observed phase. The normal evaluator does not store extraction text. Safe failure codes distinguish output limits, refusal, invalid JSON/schema and generic failures where available. See [the benchmark checkpoint](../benchmarks/orders/README.md) for the gated runner and public export. Never commit private case reports or captured extractions.

Standard case records include the original JSONL line number and supplied case ID,
expected and proposed SKU/quantity/unit/date, expected and actual intent,
review status, mismatch flags, usage and latency. They do not include raw
messages, evidence, model ambiguity text or error bodies. Free-text validation
issues are mapped to fixed diagnostic codes; unrecognized issues are grouped
as `other_validation`. Counts of review reasons are per case and can overlap.
Input IDs, category names and structured order fields must also be approved and
de-identified; keep all reports private and outside version control.

The original `false_order_intents` combines `false_non_order_detections`
(a true non-order classified as new/modify/cancel) and `ambiguous_as_order`
(an ambiguous case given an order intent). These are intent-label mismatches,
not necessarily unsafe accepted orders. `additional_reviews` counts cases
reviewed outside the mandatory-review labels, not proven unnecessary reviews.
`correct_with_review` counts exact matches that require review. The
`order_exact` counter compares snapshots independently of intent (including
null snapshots); `exact` requires both. The evaluator still models only the
single-model deterministic gate, not the complete worker, fallback or UI.
To target follow-up evaluation after inspecting a report, repeat
`--category` with one or more category names; counts refer to the selected subset.

## 6. First live synthetic baseline (2026-11-28)

Maintainer-reported output, commit `3ed9bf049197a11b58e4ef25f8c4e945ccf8a3f1`,
GPT-6 Luna, 360 generated cases, no fallback evaluation. That source revision used prompt 1.2 and generated a four-product demo catalog (P001–P004). The exact workbook hash from the historical run is not available here. The current prompt 1.3, ambiguous-review behavior and expanded 44-product demo catalog have not been evaluated by this baseline; do not interpret its scores as current model accuracy:

| Metric | Value |
| --- | ---: |
| Exact intent and snapshot | 332/360 (92.22%) |
| Detected order intents | 320/320 |
| False order intents (legacy combined definition) | 24 |
| Review | 141/360 |
| Correct with review (derived) | 113 |
| Wrong with review (derived) | 28 |
| Eligible without review (derived) | 219 |
| Unsafe without review | 0/219 observed |
| Mandatory reviews detected | 100/100 |
| Additional reviews (derived) | 41 |
| Errors | 0 |
| Input tokens | 283722 |
| Output tokens | 72192 |
| Total elapsed seconds | 692.73 |

The earlier evaluator did not preserve individual predictions. The exact cases
and causes cannot be recovered from aggregates. The 16-category templates
are correlated, not an independent sample of commercial traffic; zero observed
unsafe acceptances does not establish zero risk. Do not loosen deterministic
rules solely to reduce review. First rerun with diagnostics; inspect failures and
review reasons, then make targeted changes and measure on a separately labeled
holdout with varied wording and unseen cases. Use actual approved business data
and thresholds for a final supervised pilot. Keep AUTO_ACCEPT=0 meanwhile.


## 7. Completed text-order evaluation (2026-12-13)

The final one-shot synthetic holdout comparison at
`f693dba0847bbb481a24e213b9ef58634e80334a` used 75 reserved cases and the same
frozen order implementation, catalog and trusted operation instructions
for both providers. Qwen3.5-4B achieved 64/75 exact intent and snapshot
matches (85.33%); GPT-6 Luna achieved 61/75 (81.33%). Exact snapshot
matches, including null snapshots, were 74/75 and 61/75, respectively.
Both had zero inference errors and zero incorrect results without
review. Each missed five mandatory-review labels, even after excluding
the policy exception for exact pure line removals (none in this sample).
Automatic acceptance remains disabled.

See the [completed benchmark record](../benchmarks/orders/README.md#final-results-and-decision)
for provenance, review counts, timing, historical comparisons, cost and
limitations, and the [evaluated order profile](CONFIGURATION.md#evaluated-order-profile)
for configuration. The final holdout is private and is not an ongoing
development suite. No repeat runs or tuning against its individual
cases are planned. Use a separately authorized business-specific dataset
and the existing deployment acceptance checklist before real traffic.
