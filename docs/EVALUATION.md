# Evaluate AI accuracy and cost

Start here after the offline demo and before connecting real WhatsApp traffic. The benchmark calls a model on labeled examples; it does not simulate the full operator workflow.

## 1. Prepare the examples

`scripts/evaluate.py` performs real, paid API calls and prints aggregate counts only. Use an approved de-identified dataset; the evaluator expects text already cleaned of any personal data. It uses the same masking and model adapters as the application; nevertheless free text may contain personal data. Test independently of live orders. Never commit real conversations.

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

Repeat for the alternative model and compare `detected_order_cases / order_cases`, `false_order_intents`, `exact / cases`, `review / cases`, and `unsafe_without_review / cases`, tokens and latency. The latter estimates errors that would pass these deterministic gates; it is not a formal error bound. Cases with API errors count as review and not exact. This evaluates one model at a time, not the full webhook, worker or fallback. The fallback remains disabled until evaluation. No live benchmark has been run in this initial package.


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
