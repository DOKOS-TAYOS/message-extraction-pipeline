# Changelog

## Unreleased

- Integrated time extraction 2.1 into the separate `time_tracking` pilot worker,
  retaining local validation, persistence and mandatory human review.

- Prepare a release-pinned Caddy container with corrected Go dependencies,
  a no-exception vulnerability gate and a synthetic HTTPS/proxy smoke test.

- Added an Inno Setup installer for native Windows with verified Python and
  optional Caddy, a readiness check, recoverable updates, and data-preserving
  removal.
- Added an isolated installer workflow and optional loopback compatibility
  tests for real Caddy and llama-server.
