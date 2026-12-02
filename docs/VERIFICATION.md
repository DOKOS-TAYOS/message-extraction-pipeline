# Verification

The initial source snapshot was verified on Windows with a clean Python
3.12 virtual environment. A fresh install from the current development
requirements, the dependency checks and all 63 tests passed.

Reproduce the checks in an activated virtual environment. Windows time-zone data is installed from the pinned requirements.

~~~sh
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m pip check
python -m scripts.dependency_licenses
python -m pytest -q
~~~

The tests cover grouping and deduplication, order changes and cancellations,
product and quantity validation, evidence matching, pseudonymization and
restoration, provider fallback, signed webhooks, authentication, retries,
Excel and JSON export, and SQLite backup and retention. They use synthetic
data and mocked API responses.

Production validation still requires live provider and WhatsApp test-number
integration, a representative workbook and catalog, restore testing and
a supervised pilot. See [security findings](SECURITY.md),
[dependency licensing](DEPENDENCIES.md) and the [publication checklist](PUBLICATION.md).

## Technical hardening verification

Clean Python 3.12 virtual environments on Windows and Alpine Linux passed
pip check and all 63 tests. The Windows dependency audit found no known
vulnerabilities. Ruff lint and format checks passed. The offline demo
generated and served synthetic workbooks. Isolated Compose verification
covered trusted local HTTPS, the health check, non-root execution, manual
review of a synthetic message, Excel export, restart persistence, online
backup and JSON export after restoring into a fresh data directory.

### Container audit

Trivy 0.76.2 used the database updated at 2026-11-28 13:03 UTC for all
linux/amd64 scans. Sizes are the bytes reported by Docker image inspect.
Counts are vulnerability records by severity.

| Image | Bytes | Critical | High | Medium | Low | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| App baseline (Debian slim) | 53,451,171 | 0 | 54 | 84 | 82 | 15 |
| App final (Alpine) | 33,125,268 | 0 | 0 | 0 | 0 | 0 |
| Caddy baseline and final | 24,811,438 | 0 | 2 | 14 | 4 | 1 |

- App baseline ID sha256:0864b023ce9d9fa39893b9259a2b5154e6408247042df55649b80b829295e0f3
- App final ID sha256:f389e4fb88cc9c096af0a07c7497140dcb9f4da9c0a038bebcf88a999cdaa433
- Caddy registry digest sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0

The Debian baseline had high findings largely in util-linux, SQLite and
OpenSSL. A compatible zstd update existed. The smaller Alpine build
installed the same Python dependencies from binary wheels. Updating
Kerberos to 1.22.3-r0 removed 16 high findings in the initial Alpine build.
The OpenSSL and zlib updates removed the 11 remaining low and medium records.
The runtime omits pip from its final filesystem. The base image's underlying
layers remain relevant to redistribution.

CycloneDX SBOMs were generated for both final images. Both contain components
with separate redistribution requirements, including BusyBox under GPL terms
and permissively licensed OS and language packages. Preserve the applicable
license notices and provide corresponding source where required. See
[dependency licensing](DEPENDENCIES.md) and the
[remaining Caddy findings](SECURITY.md).

## Synthetic live integration and follow-up tests

On 2026-11-28, the maintainer completed a manual integration trial with the
Meta test number, a temporary HTTPS tunnel, GPT-6 Luna and a synthetic catalog.
The extracted first order matched the requested products and quantities, and
the exported workbook was inspected. The maintainer reported completion of
the follow-up scenarios; a contextual correction required review and an
explicit instruction-injection example demonstrated a missing warning.
The manual approval gate remained enabled. This is not a statistically
representative evaluation or a production deployment.

Follow-up regression cases cover local instruction warnings, optional quantity
limits, preservation of review through fallback and non-order classifications,
actual serialized mock HTTP payloads, identifier restoration and benchmark
labels. Run `python -m pytest -q` and the repository's Ruff checks on the
updated checkout. The historical test counts above describe their original snapshots, not the current suite. Current results are available in [GitHub Actions](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions); check the exact commit before publication. The expanded demo catalog and conditional review drafts have regression coverage; this does not establish live model accuracy. The reproducible 360-case generator needs no paid API; run
the separately authorized evaluator for model accuracy and cost results.
See [EVALUATION.md](EVALUATION.md) and [SECURITY.md](SECURITY.md).


## Native Windows pilot verification

The Windows installer and modular configuration were integrated in PRs
[#13](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/pull/13) and
[#14](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/pull/14).
The validated PR #14 head was `319a9aecff4e1d9bd33f2a2883c11abc2b3881b8`;
its squash merge was `6e9c42dfc264621cba6ce63de9586e205ef5b0c5`.

On 2026-12-01, the following CI runs passed for the PR head:

| Check | Evidence |
| --- | --- |
| Python 3.12/3.13 on Windows and Ubuntu, Ruff and secret scanning | [Tests](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/46709332557) |
| Resolved dependencies and container images | [Security audit](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/46709332489) |
| Native installer, isolated Windows setup, task permissions, recovery, update and removal, real local llama-server | [Windows installer](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/46709332542) |

The installer rejected an invalid staged mapping without interrupting the
running release, recovered an interrupted update, and preserved the synthetic
order and configuration through removal. The audit confirmed updated Alpine
OpenSSL packages in the derived Caddy image, retaining the reviewed Caddy
binary. Two previously documented Go findings remain (see [SECURITY.md](SECURITY.md)).
The Windows installer is unsigned; the separate Windows Caddy binary was not
independently rescanned in this review. A maintainer-reported acceptance attempt
on a different Windows PC was blocked before installation by Code Integrity
(application-control events 3077 and 3033). No protection was relaxed. This
is not a successful acceptance test of that PC. Cloud-provider adapters have
mock coverage, not comprehensive live validation. The local llama-server
fixture verifies protocol compatibility, not business-model accuracy.

No signing service is configured, and no commercial binary release is implied
by the CI artifact. Check the [installation acceptance checklist](INSTALLATION.md#before-switching-to-real-messages)
on the actual target PC or VPS before processing real orders. Post-merge CI
must be checked separately when available; the links above document the
validated PR head, not a fresh run on the merge commit.
