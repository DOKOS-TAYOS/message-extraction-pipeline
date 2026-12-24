# Changelog

## Unreleased

- Show a visible Windows startup error for inaccessible or invalid protected
  desktop settings and instance-lock conflicts; preserve encrypted state and
  document explicit, data-preserving recovery.

- Add an optional isolated keyless local desktop preview, rejecting cloud
  profiles and third-party credentials at persistence and service startup.
  Keep the ordinary desktop profile switch and server behavior unchanged.

- Require affirmative purpose-specific desktop mail access before EML parsing
  and Outlook OAuth/folder preview, including cached Outlook authorization.
  Bind import dialogs to the active connected session and reject stale
  operations; fictional pilot only, not a production privacy clearance.

- Clarify complete order cancellations in the extraction prompt: emit no line
  operations or delivery date, distinguish line removal and mixed requests, and
  retain mandatory review.

- Complete missing delivery dates deterministically for reviewed new-order
  drafts when a single message gives an unequivocal today, tomorrow or day-after-
  tomorrow delivery cue.

- Add an isolated, unqualified work-report classification candidate with
  position-bound evidence reconstruction and explicit conflict references.
  The existing runtime remains unchanged.

- Resolve repeated date references by their position inside each activity's
  evidence, and separate export-field, evidence-support and literal-oracle
  evaluation for time records.

- Integrated time extraction 2.1 into the separate `time_tracking` pilot worker,
  retaining local validation, persistence and mandatory human review.

- Accept narrowly formatted intent evidence and unique contextual SKUs on
  existing orders while retaining literal operation evidence and review gates.

- Prepare a release-pinned Caddy container with corrected Go dependencies,
  a no-exception vulnerability gate and a synthetic HTTPS/proxy smoke test.

- Added an Inno Setup installer for native Windows with verified Python and
  optional Caddy, a readiness check, recoverable updates, and data-preserving
  removal.
- Added an isolated installer workflow and optional loopback compatibility
  tests for real Caddy and llama-server.
