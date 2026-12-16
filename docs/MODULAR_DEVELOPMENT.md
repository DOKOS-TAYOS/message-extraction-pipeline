# Modular development plan

Tracking issue: [#37](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/issues/37).
This is a forward-looking plan, not a description of shipped capabilities.

## Principles

One repository, one process, one active module per installation and one SQLite
database per instance. Keep the existing orders deployment, API and data
compatible. Select a module explicitly at startup; never route between modules
with an LLM. No plugin discovery, agent framework, extra service or direct ERP
integration. Reuse the privacy boundary, sources, audio, inference budgets,
providers and deterministic validation. Prefer existing dependencies and simple
typed functions. Add external code only after checking provenance, commercial
redistribution compatibility and license notices (MIT preferred). Windows
installation and a possible future Microsoft Store package must remain feasible;
Store certification and distribution are separate, unverified work.

## Incremental milestones

| Stage | Deliverable | Acceptance |
| --- | --- | --- |
| M0 | Baseline and roadmap | Record existing test and model evidence; preserve order behavior. |
| M1 | Extract common preparation, queue and worker boundaries | Existing tests, no change to order prompts, outputs, API or database. |
| M2 | Orders as first module; explicit static selection | Legacy defaults to orders; unknown module fails before touching data; no inactive module initialized. |
| M3 | Time tracking with synthetic fixtures | Authorized sender mapping, catalog retrieval, evidence-backed duration/date and issue resolution, manual review, idempotent approval and CSV exports. |
| M4 | New issue drafts | Validated JSON schema, stable provisional IDs, pending reconciliation; no remote creation. |
| M5 | Work reports | Validated fields, local reference data, reviewed drafts and deterministic template rendering. |
| M6 | Packaging and acceptance | Installer/configuration parity, migration/recovery checks, bounded model comparison and supervised pilots. |

Do not force a universal schema for order, time and report state. Extract a
shared contract only when its consumers and invariants are clear. Keep the
order schema and historical data intact until migration tests justify changes.

## Orders preservation gate

Preserve the validated order prompts, request/schema, inference settings,
privacy mapping, retrieval, business validation, fallback and review behavior.
Prefer adapting a new module or retaining limited duplication over changing
orders. Before merge compare the original baseline 086cae965575cdb34e6ea7d5ca09d58cce180a61
and proposed head at the provider boundary and with identical captured model
responses; run the existing 75-case holdout with matched model/configuration
and the hard 1800-second budget per live run. Record exact matches, mandatory
review recall and unsafe-without-review; investigate every regression. Full
CI is necessary but does not establish real-model equivalence. The new
frozen-source guard and synthetic facade comparison are partial evidence,
not a substitute for holdout and full-worker replay. Do not merge until the
maintainer authorizes integration after the preservation gate.

## Time tracking

Use validated CSV catalogs for users and channel identity bindings, projects,
epics, issues, assignments, periods and optional aliases. Eligibility is a hard
local authorization check; an active period is a ranking preference, not proof
of intent. Retrieve a bounded candidate list by ID, exact aliases, normalized
text and project/epic descriptions; reuse RapidFuzz if useful. Never send the
complete catalog by default. Model output contains proposed operations, dates,
durations in integer minutes, candidate identifiers and exact source evidence.
Unknown or ambiguous references, insufficient evidence, out-of-period dates,
corrections without a unique target and missing permissions require review or
rejection. Python performs arithmetic, validates identities and applies approved
changes transactionally. Use stable IDs/revisions and deduplication. Separate
the normalized CSV (machine exchange) from the period matrix (human review).
Export approved snapshots, not exactly-once ERP delivery. New issues are
explicitly requested drafts, not a fallback for failed matching; keep their
provisional references out of normal importable rows until reconciled.

## Work reports

Load trusted business configuration, approved reference files and a schema.
Extract facts and concise professional wording; never invent completion,
materials, identities or measurements. Review missing mandatory fields and
uncertain claims. Persist structured drafts; render approved content using
deterministic templates. Start with JSON and simple text/HTML; add XLSX or
DOCX after representative templates and compatibility/license checks.
Do not execute template expressions from untrusted input.

## Evaluation

Keep unit and integration CI offline with synthetic data and mocked providers.
Preserve existing order holdout and keep new development and holdout sets
separate. Evaluate one model per run: the configured GPT-6 Luna cloud endpoint
and the maintainer's local llama.cpp/Qwen3.5-4B endpoint. No paid calls in CI
by default. Use a hard wall-clock limit of 1800 seconds for each live benchmark,
including startup, inference, timeouts and report finalization. Reserve time for
finalization, cap individual calls by remaining budget, disable hidden retries,
and retain partial results labeled incomplete if a deadline is reached. A
supervisor must terminate a hung process; an ordinary HTTP read timeout is
not a hard total deadline. Record dataset hash, exact code SHA, prompt and
provider/model/quantization configuration, latency, usage, coverage, errors,
exact matches, mandatory review recall and unsafe-without-review counts.
Report time tracking entry-level ID/date/minutes accuracy and work report
field accuracy, unsupported assertions and missing required fields. Do not
claim model quality based on JSON validity or synthetic tests alone. Existing
benchmark commands are not yet guaranteed to meet the new deadline; implement
and test the bounded runner before live evaluation.

## Future modules (backlog, not commitments)

| Module | Output |
| --- | --- |
| Meeting minutes | Structured decisions, actions and meeting minutes |
| Expense reports | Reviewed expenses with evidence and export |
| Incident reports | Incident records with severity and follow-up |
| Inventory movements | Validated stock movement proposals |
| CRM activities | Customer interaction records |
| Quality inspections | Structured inspection results |
| Maintenance requests | Reviewed maintenance tickets |

Add new domains only after the first two new modules prove the shared
interfaces. Keep privacy, human review and external integrations explicit.
