# Security review and operating limits

Review date: 2026-11-27. Scope: inbound HTTP, source configuration, HMAC/authentication/CSRF, privacy boundary, provider response, deterministic validation, worker/SQLite, Excel/JSON, maintenance, package/deployment configuration and existing tests. This is a targeted defensive code review, not a penetration test, comprehensive CVE scan or GDPR certification.

## Findings and changes

| ID | Severity | Finding and impact | Change / verification |
| --- | --- | --- | --- |
| BUG-01 | HIGH | FastAPI 0.128.2 affected by published query/form parameter DoS ([GHSA-f56c-v883-vx8r](https://github.com/fastapi/fastapi/security/advisories/GHSA-f56c-v883-vx8r)). | Pinned to the upstream fix, 0.163.2. The clean installation and regression suite passed. |
| BUG-02 | HIGH | python-multipart 0.0.29 affected by [CVE-2026-53539](https://github.com/advisories/GHSA-5rvq-cxj2-64vf); form limits also relied on Starlette parsing. | Remove dependency and accept only bounded URL-encoded forms. Tests reject oversized/multipart/excess-field requests. Scan resolved Starlette version separately. |
| BUG-03 | HIGH | `domain.propose` could accept a quantity not present in the supplied evidence or a new date not expressed in the source. | Explicit numeric quantity and unit check; multiple conflicting same-unit amounts, signed or ambiguous-separator amounts, and new non-ISO dates require review. Regression tests; does not guarantee semantics or detect every hallucination. |
| BUG-04 | HIGH | Repeated spaces in IBAN and plausible mistyped CIF check characters could leak; custom numeric context could send obvious phone IDs. | Conservative patterns broadened, fail on recognizable numeric identifiers; instructions also masked. Regression tests; other PII can still leak. |
| BUG-05 | MEDIUM | Non-ASCII inputs to string `compare_digest` could raise instead of deny. Untrusted Meta fields were coerced (`None` → string, fractional timestamp truncated). | Byte comparison; strict field checks; regression tests. |
| BUG-06 | MEDIUM | Late completion/failure from a previous processing attempt could overwrite a recovered job. | Transactional state/attempt guard, stale completions rejected; regression tests. Single-worker constraint remains. |
| BUG-07 | MEDIUM | Optional fallback failure discarded a useful primary proposal and retried it. | Preserve proposal in manual review and log only exception type; regression test. |
| BUG-08 | HIGH | Case-insensitive Excel column collisions could overwrite another mapped field; merged input cells not rejected early. | Validate physical column indices for both catalog and export, disallow merged mapped cells; regression tests. |
| BUG-09 | LOW | Compact ISO dates accepted by parser but did not match stored canonical dates in export filter. | Require canonical ISO format; regression test. |
| BUG-10 | MEDIUM | Backup was initially created with ambient permissions; failed backup could be left on disk. | Create private target first, remove failed backup; existing backup/retention test. Added ignore rules for common environment, logs, database and evaluation files. |
| BUG-11 | MEDIUM | Provider HTTP clients could follow redirects when a custom client was supplied. | Explicitly disable redirects on each built-in provider call; existing mock-provider tests. |

## Residual risks and pre-production gates

- **Inference safety:** a schema, evidence quote and numeric checks cannot prove intent, negation, operation type or full extraction. An LLM can misclassify an actual order as non-order. The default remains `AUTO_ACCEPT=0`. Test real vocabulary and failures before accepting anything automatically.
- **Privacy:** regexes do not identify all names, addresses, unusual formatting or obfuscated identifiers. They are intentionally conservative and may mask some SKUs. Raw messages, order snapshots and identifiers remain local and sensitive; use protected disks and backups, access control and retention procedures. Do not put sensitive data in schema metadata or keys. No claim of anonymization is made.
- **Authentication and abuse:** single Basic Auth credential over HTTPS, no built-in per-user roles or MFA. Basic bounded operator throttling is described below. Use strong secrets, provider firewall, restrict access to operator routes via VPN/identity proxy where practical, monitor abusive requests and provider spend. Preserve public signed webhook reachability. Signed ingestion credentials are trusted; rotate them if compromised. No anonymous sending or ERP write endpoint exists.
- **Dependencies:** the pinned set passed a clean Python install and the regression suite. Prior dependency and image scans are summarized in the [publication audit](PUBLICATION.md). Rerun both scans in the intended environment and exercise the full Compose/TLS deployment before production.
- **Operational safety:** one process and one worker only, SQLite on local disk, pending reviews do not block later inference for the same customer, but dependent approvals are ordered and stale context requires reprocessing; export blocks for pending jobs. Snapshot export is not exactly-once dispatch; never import it twice without reconciliation. A single VPS is not high availability. Maintain off-host encrypted backups and test restoration.
- **Integration:** live Meta/OpenAI/other providers, real catalog and template, real traffic/load, legal agreements and user workflows remain unvalidated. Native email adapters and ERP dispatch remain future extensions.

See [VERIFICATION.md](VERIFICATION.md), [PRIVACY.md](PRIVACY.md), [INSTALLATION.md](INSTALLATION.md), [WHATSAPP.md](WHATSAPP.md), and [DEPENDENCIES.md](DEPENDENCIES.md).

## Second review: additional regression cases

This review covered user-visible order validation, signed input normalization, configuration, and operator navigation. No new runtime dependency or database migration is required.

| ID | Severity | Defect and correction |
| --- | --- | --- |
| BUG-12 | HIGH | A quote such as `3 kg tomate pera` was accepted inside `13 kg tomate pera` or `1,3 kg tomate pera`. Require literal quote boundaries and route signed numeric evidence to review. |
| BUG-13 | HIGH | Repeating an identical operation and its evidence could double a quantity. Reused evidence for the same SKU now requires review (including genuinely repeated identical quotes). |
| BUG-14 | MEDIUM | The last-100-orders view could hide older open orders. Show open orders first and provide bounded pagination. |
| BUG-15 | MEDIUM | Whitespace-only IDs and control characters in sender IDs could enter SQLite and break downstream exports. Reject invalid identifiers at the source boundary; check UTF-8 compatibility. |
| BUG-16 | MEDIUM | Duplicate keys in the source configuration were silently overwritten by JSON parsing. Reject duplicate keys. |
| BUG-17 | MEDIUM | Export row settings coerced strings or fractional values to integers. Require actual integer row bounds. |

The 15 added regression cases include 12 failures on the unmodified baseline and three already rejected inputs. All 63 tests passed locally after the corrections. This does not demonstrate model accuracy or cover the entire dependency attack surface. See [VERIFICATION.md](VERIFICATION.md) for the clean-snapshot checks.

## Continuous checks and residual container findings

Pushes and PRs run Python 3.12 and 3.13 on Linux and Windows, Ruff and a redacted
Gitleaks scan. The dependency and image workflow runs for relevant PRs and
main changes, weekly and on demand. It audits resolved Python dependencies
with pip-audit, scans both images with Trivy, and generates inventory-only CycloneDX SBOMs. GitHub stores them when artifact quota is available. Storage failures produce a warning. The vulnerability gate still runs.

The previous official Caddy 2.11.9 binary contained two reviewed high findings:
CVE-2026-78661 (Go HTML parser; fixed in x/net 0.62.0) and CVE-2026-116587
(go-jose v3 RSA/JWK handling; no v3 fix). The configured reverse proxy does
not parse HTML or accept submitted JWKs.

The proposed replacement preserves the official Caddy v2.11.9 source
([release commit 0d98caea](https://github.com/caddyserver/caddy/commit/0d98caea58f794f88e709b1bef2880996a471bca)).
It builds the release's standard entry point with pinned Go dependency updates
taken from [upstream Caddy commit 23ef0d17](https://github.com/caddyserver/caddy/commit/23ef0d17ecbf79da414e48e2918886d4d1356d34).
The first development-branch build removed the two original findings, but
Trivy interpreted its unversioned main module as v2.0.0 and reported older
Caddy CVEs. The replacement uses the real v2.11.9 dependency version in Go
build metadata rather than suppressing those reports or changing scanner data.
The build verifies the pinned release revision, Go module checksums and
linked Caddy/dependency versions (x/net 0.62.0, go-jose v4.1.9 and no go-jose v3).
Both builder and runtime base images are digest-pinned; the existing Alpine
security refresh remains. The resolved Go manifests and binary build metadata
are retained in the image. No high/critical vulnerability exception remains.
Trivy must identify the Caddy Go binary, scan both runtime images and report
no high/critical findings. A synthetic HTTPS test must also pass with the
shipped Caddyfile, including HSTS, reverse proxy, POST and the 1 MB body limit.

Do not deploy the proposed image until these gates pass. CI uses a local
certificate authority, not a public ACME issuance test. Verify the real
deployment, including DNS and public certificate renewal, before production.
The native Windows Caddy installation is a separate dependency surface and
is not changed here. Retain the previous official image as the rollback
reference; switch back to a corrected official release when available.

## Lessons from the synthetic WhatsApp pilot

A real test-number message traversed Meta, the temporary HTTPS tunnel, the
local service, the AI provider, human review and Excel export. The maintainer
reported successful synthetic order changes, cancellation and a new order.
A contextual correction was conservatively flagged. A message that explicitly
asked the model to ignore its instructions and add 999 kg to a 6 kg potato
order produced a proposed total of 1005 kg without an incident. The existing
manual review gate prevented automatic application.

The built-in validator now flags common Spanish/English instructions directed
at the system, even if the model labels the message as `non_order`. The
heuristic is local and independent of the model; it is not a general prompt
injection detector. Optional per-SKU consolidated quantity and change limits
provide an additional deterministic review gate. Both primary and fallback
model proposals use the same built-in validator. A custom validator is trusted
code and must preserve equivalent safeguards. See [EXCEL.md](EXCEL.md).

Offline regression tests exercise the full serialized HTTP request of both
built-in adapters with synthetic identifiers and verify local restoration of
evidence. This is controlled evidence for supported patterns, not a live
packet capture or proof that arbitrary personal data is anonymized. Keep raw
messages, credentials and production records out of the repository and logs.
Continue using `AUTO_ACCEPT=0` until business-specific quality and security
acceptance criteria have been met.

## Built-in operator throttling and inference guard

The application now limits requests per client address and channel (HTML panel
or operator API), with defaults of 600 requests and 30 failed credential
checks per 60-second fixed window. Ordinary missing Basic credentials do not
count as failed guesses. A limit returns HTTP 429 with Retry-After.
Webhook and JSON ingestion and health checks are not throttled by these
operator limits. The in-memory counters reset on restart and retain at most
1024 addresses each; they are not a distributed DDoS defense. The application
uses the ASGI client address; configure the reverse proxy and trusted
forwarded addresses carefully. Shared proxy addresses can share quotas.
Use perimeter rate limits for hostile public traffic. Keep access credentials
strong and independent; do not treat throttling as an authentication factor.

Optional AI call limits count reservations before provider calls, including
fallbacks, retries and failed calls, persistently by UTC calendar day/month.
Optional token limits use recorded successful response usage and are soft
thresholds: an in-flight call can exceed the remaining token threshold, and
failed calls may not report tokens. They are not a billing guarantee; use
provider-side spend limits too. Reaching a limit sends the affected batch
to manual review without discarding its messages. Reprocess explicitly after
the limit resets or is adjusted. All inference limits default to disabled.

New database and operational log files are created privately, with POSIX
permissions tightened for existing application-owned files; existing
permissive dotenv files trigger a warning on POSIX. Restrict the entire data
directory, rotated logs, exports and configuration, and configure Windows
ACLs and disk encryption separately. Standard SQLite remains unencrypted.
Automatic resolved-text cleanup is opt-in. It is not secure erasure of
WAL files, snapshots, backups or exported data.

Optional encrypted backups use the independently maintained age command-line
tool and an X25519 public recipient. The consistent SQLite snapshot is
serialized in memory and passed to age without a plaintext staging file.
Keep the decryption identity offline and separate from the server and its
backups. Restore only to a new path and verify integrity. This does not
encrypt the live database, other application files or process memory.

Configuration rejects non-binary demo/automatic acceptance/order-access
flags and reused authentication secrets, including bridge signing secrets.
A deployment with reused credentials must generate separate secrets before
starting again; no valid existing independent configuration needs changing.
