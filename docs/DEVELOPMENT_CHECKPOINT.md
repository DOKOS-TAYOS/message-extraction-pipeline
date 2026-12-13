# Development checkpoint

Tracking issue: #37. Baseline: `086cae965575cdb34e6ea7d5ca09d58cce180a61` on main.

## Evidence at the baseline

- GitHub Actions push runs: Tests 49120123619 and Dependency and image
  security 49120123615 both succeeded.
- Existing text-order evaluation in docs/EVALUATION.md records the 75-case
  holdout on f693dba0847bbb481a24e213b9ef58634e80334a: Qwen3.5-4B 64/75 exact,
  GPT-6 Luna 61/75 exact; zero observed unsafe-without-review and five
  missed mandatory-review labels each. Not evidence of new-domain quality.
- The order inference core (app/pipeline.py, app/providers.py) is already
  domain-independent; app/llm.py, app/worker.py, app/store.py and app/main.py
  retain order coupling.

## First increment

Extract pure message/timezone preparation, trusted instruction composition
and prompt versioning into app/task_context.py. Preserve app/llm.py as the
existing order-facing compatibility facade; keep its public signatures and
prompt text unchanged. Focused regression tests are included. No new runtime
dependency, database migration, provider calls or module selection yet.
Current change verification is tracked by the PR, not inferred from baseline CI.

## Next increment

Inspect the complete worker and store transaction boundaries and their tests.
Separate domain-neutral inbox, usage, retry and audio operations from order
state transitions in small behavior-preserving changes. Do not move the
entire database or invent a generic domain persistence layer. Before enabling
module selection, test legacy data and API compatibility and enforce database
identity. See MODULAR_DEVELOPMENT.md for milestone acceptance criteria.

## Local validation

Use the repository's existing virtual environment, with Python 3.12/3.13,
and run the commands in CONTRIBUTING.md. Do not modify the user's working
tree or run against real data. Real-model tests are deferred until the
bounded benchmark runner is implemented. No Work or Codex is required for
this increment. The remote branch/PR and this document are the source of
truth for continuation; check the current SHA and CI before further edits.
