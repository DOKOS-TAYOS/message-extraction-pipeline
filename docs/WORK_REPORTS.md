# Work reports (M5)

Offline synthetic implementation; not selectable in the application. This is
a first representative schema, not a production business template.

Use the existing validated local CSV catalog as the trusted reference
configuration. A trusted operator selects one assigned issue as the report
reference (no inference of identity or authorization). Pass a fresh catalog
snapshot for each operation. The sender binding and issue assignment must
remain valid for extraction, review, approval and rendering. The operator
authenticates upstream; actor strings are not credentials. The caller owns
inference reservations and timeouts. No production router or worker is added.

`extract_report` uses the shared provider and masking pipeline unchanged.
Only the bounded message lines reach the provider, not the reference
catalog or sender metadata. The strict schema classifies each complete
nonblank line as activity, material, measurement, status, date, other or
uncertain, with its one-based line number and exact evidence. At most
4,000 message characters and 40 lines. Local validation rejects changed,
duplicate or omitted evidence, uncertain claims and missing activity.
The receipt date is trusted metadata, never an inferred work date.
There is no arithmetic, completion inference or invented measurement.
Semantic classification and completeness of the original report still
require human review; exact quotes do not prove truth.

`ReportStore` uses its own work_reports.sqlite3 (application ID 0x4D455052,
schema 1), rejects other module databases and stores one draft per
source/message ID. Conflicting identity replays fail. It retains the
original message, latest structured revision, actor and state audit.
Reviewers may revise the classification against unchanged evidence.
Only explicit approval of the current valid revision permits rendering;
rejection is terminal. Exact same decision retries are idempotent.
Approved reference title is pinned; current authorization is still checked
at rendering. The draft's source text and evidence are private; encryption,
retention and backup policy remain M6 responsibilities.

`render` returns UTF-8 deterministic JSON and plain text from the same
approved snapshot, sorted by source line, with reference ID/title and
receipt date. It does not write files or execute templates. No HTML,
spreadsheet, DOCX, external delivery or ERP integration. Wording is
source-exact rather than paraphrased; richer business-specific fields and
templates need representative examples before extending this schema.

Synthetic tests cover privacy, local authorization, persistence, stale
revisions, rejection, unsupported or omitted evidence, uncertainty,
determinism and cross-module database identity. No paid inference.

## Experimental position-bound candidate (reference-1)

`app/report_reference_candidate.py` is an explicit, offline-comparison
entry point. It is not selected by the pilot router, configuration, or
production path; the existing `report_task.py` remains unchanged.
`extract_candidate_report` takes the same arguments and returns the same
context, extraction and usage as `extract_report`. It reuses the authorized
request context, masked provider pipeline, output facts, and existing
`validate_report` contract. The caller still owns budget and timeouts.

The model returns an ordered vector of exactly one category per nonblank
source line, plus a bounded list of explicit unresolved cross-line conflict
pairs. The schema fixes the vector length for each request. The local
processor reconstructs source evidence verbatim, rejects mismatched lengths
and invalid/duplicate conflict pairs, and projects only referenced conflict
lines to the existing `uncertain` category. Intrinsic uncertainty is still
a category. Clear negative statements, resolved corrections and different
events are not by themselves contradictions. Neither structural validity nor
source-exact evidence proves the model's categorization or identifies all
semantic contradictions.

Offline regression checks (no provider network calls):

```sh
python -m unittest discover -s tests -p test_report_reference_candidate.py
```

These tests verify authorization, evidence and position identity, strict
schema constraints, fail-closed references, the existing uncertainty block,
and matched semantic requests for the actual OpenAI and llama.cpp adapters
using synthetic HTTP responses. The baseline runtime remains unchanged.
They do not measure real model accuracy.

Before a live comparison, freeze the candidate, model profiles, equal
request settings, development labels, and evaluator; use the existing
`scripts/module_evaluation.py` scorer on the restored predictions. Archive
provider responses privately to distinguish category/conflict errors from
evidence/validation errors. Measure exact report and fact accuracy,
uncertainty recall, false blocking, coverage, latency and usage separately.
No reserved confirmation data or paid inference is authorized by this
candidate. Automatic report extraction remains disabled for production;
a later independent supervised assessment and explicit decision are required
before any runtime change.
