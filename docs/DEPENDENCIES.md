# Dependencies and licensing

The original application and its documentation use [MIT](../LICENSE).
Third-party packages retain their own licenses. Installing them does not
relicense them. MIT does not grant provider API rights or trademark rights.

## Direct dependencies

| Package | Pinned version | License | Purpose |
| --- | --- | --- | --- |
| [FastAPI](https://pypi.org/project/fastapi/0.163.2/) | 0.163.2 | MIT | HTTP |
| [Uvicorn](https://pypi.org/project/uvicorn/0.55.0/) | 0.55.0 | BSD-3-Clause | ASGI |
| [Pydantic](https://pypi.org/project/pydantic/2.14.4/) | 2.14.4 | MIT | Validation |
| [HTTPX](https://pypi.org/project/httpx/0.29.0/) | 0.29.0 | BSD-3-Clause | HTTP client |
| [openpyxl](https://pypi.org/project/openpyxl/3.1.5/) | 3.1.5 | MIT | Excel |
| [RapidFuzz](https://pypi.org/project/RapidFuzz/4.0.1/) | 4.0.1 | MIT | Product matching |
| [defusedxml](https://pypi.org/project/defusedxml/0.7.1/) | 0.7.1 | PSF-2.0 (wheel label: PSFL) | XML |
| [Jinja2](https://pypi.org/project/Jinja2/3.1.6/) | 3.1.6 | BSD-3-Clause | HTML |
| [python-dotenv](https://pypi.org/project/python-dotenv/1.2.4/) | 1.2.4 | BSD-3-Clause | Local configuration without shell evaluation |
| [tzdata](https://pypi.org/project/tzdata/2026.6/) (Windows) | 2026.6 | Apache-2.0; IANA data public domain | Time zones |
| [pytest](https://pypi.org/project/pytest/9.2.0/) | 9.2.0 | MIT | Dev only |

## Optional audio environment

The optional [local transcription setup](AUDIO.md) installs a separate runtime with faster-whisper 1.2.1, PyAV 18.1.1 and CTranslate2 4.9.2, and a pinned multilingual Whisper Small model, or optionally sherpa-onnx
2.0.3 and a pinned NVIDIA Parakeet TDT v3 INT8 export (CC BY 4.0; attribution
to NVIDIA and the sherpa-onnx project). It does not modify the main manifest or installer. The model and runtime are downloaded explicitly by the operator, not bundled. The separate transitive dependency inventory, security review and redistribution review are still required before commercial audio deployment. Experimental Cohere Nano additionally uses [CrispASR 0.8.57](https://github.com/CrispStrobe/CrispASR/tree/v0.8.57) (MIT-declared, pinned CPU wheels) and the Apache-2.0-declared GGUF model; review bundled native libraries and conversion provenance before redistribution.

## Indirect dependencies

Clean Python 3.12 installs on Linux and Windows on 2026-11-27 resolved the
versions below. Excluding pip, both used nine direct dependencies with the dev
requirements installed. Linux used 19 indirect dependencies and Windows used
20. That baseline included colorama on Windows. The current Windows manifest also pins tzdata 2026.6 (Apache-2.0 with bundled IANA time-zone data). The table records the original audit
resolution. Current installations use the repository constraints.

| Package | Resolved version | License family |
| --- | --- | --- |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| click | 8.5.1 | BSD-3-Clause |
| colorama (Windows) | 0.4.6 | BSD-3-Clause |
| et-xmlfile | 2.0.0 | MIT |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| idna | 3.20 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| opentelemetry-api | 1.45.2 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pluggy | 1.7.0 | MIT |
| pydantic-core | 2.46.5 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| Starlette | 1.10.0 | BSD-3-Clause |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |

certifi uses file-level copyleft (MPL-2.0), not a ban on commercial use or
a requirement to relicense separate application files. If redistributing
certifi, retain its notices and make the corresponding MPL-covered source
available as required by the license. See the [license](https://github.com/certifi/python-certifi/blob/master/LICENSE)
and [Mozilla FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/).
Every installed distribution in the historical audit had a license file.
That wheel review included et-xmlfile's Python license, packaging's SPDX code
notice and license files in the compiled MarkupSafe, pydantic-core and
RapidFuzz wheels. The corresponding upstream sources were also inspected.
The RapidFuzz 3.14.7 review included MIT-licensed rapidfuzz-cpp and Taskflow;
Taskflow's source archive also contains separately licensed material. The
current RapidFuzz pin is 4.0.1. Do not assume the previous compiled-source
review applies to the new wheel. A pydantic-core Rust lock or embedded SBOM
can include build, test or platform-conditional dependencies; it does not
establish every component linked into an actual Windows extension. For a
binary release, reconcile the exact wheels, final collected components,
applicable notices, source provenance and redistribution obligations.

### Exact native-source follow-up (2026-12-30)

The [RapidFuzz 4.0.1 publication](https://pypi.org/project/RapidFuzz/4.0.1/)
attests both the CPython 3.14 Windows x64 wheel and the source distribution
to [commit 9357ccc](https://github.com/rapidfuzz/RapidFuzz/commit/9357ccc947b138149f39ef36a0cb0a31d8e008af).
The inspected official source distribution (`rapidfuzz-4.0.1.tar.gz`,
SHA-256 `e8605966c19d216f498e28e8f52ff9f9446dfb2df75666869bf5a8140d50216a`)
contains distinct MIT notices for RapidFuzz and its pinned rapidfuzz-cpp
4.1.0 submodule ([9947fcb](https://github.com/rapidfuzz/rapidfuzz-cpp/tree/9947fcb3e2183caad69652f7f7eec7eee21413f2)).
The 383-member archive contains no Taskflow source or license; historical
changelog mentions are not evidence of its presence in this release.
The exact source's `src/rapidfuzz/utils.cpp` uses generated Unicode 18.0.0
tables. Retain the applicable [Unicode data notice](https://www.unicode.org/license.txt)
and identify the [UCD version](https://www.unicode.org/Public/18.0.0/ucd/ReadMe.txt).
Preserve attribution for applicable CPython-derived table-generation material.
[Cython 3.3.2's output exception](https://github.com/cython/cython/blob/3.3.2/COPYING.txt)
does not impose its own license restrictions on the emitted code merely because
it generated the extensions. If the Windows wheel's generated delvewheel
loader fragment is redistributed, preserve applicable
[delvewheel 1.13.4 MIT attribution](https://github.com/adang1345/delvewheel/blob/04d8541f6e656a8dfbfe6f4dedf29fdce904ef60/LICENSE).
Review actual binary members and modification provenance, not just wheel METADATA.

For frozen Windows builds using the official CPython 3.14.11 runtime,
the CPython [HACL* refresh script](https://github.com/python/cpython/blob/v3.14.11/Modules/_hacl/refresh.sh)
pins the generated cryptographic code to commit 8ba599b. Its
[generated-code MIT notice](https://github.com/hacl-star/hacl-star/blob/8ba599b2f6c9701b3dc961db895b0856a2210f76/dist/LICENSE.txt)
is distinct from the upstream project-root license. CPython's
[Unicode database source](https://github.com/python/cpython/blob/v3.14.11/Modules/unicodedata_db.h)
identifies Unicode 16.0.0, unlike RapidFuzz's independent tables. Include
applicable native-code and data notices in addition to the interpreter's
installed LICENSE.txt. Establish exact runtime contents first; these references
do not expand the application's supported Python matrix.

#### CPython Windows native-source scope (2026-12-31)

The exact CPython 3.14.11 [Windows build dependency script](https://github.com/python/cpython/blob/28de0e370c679378fe11ef1de8aecc6df1329e99/PCbuild/get_externals.bat) and
[project defaults](https://github.com/python/cpython/blob/28de0e370c679378fe11ef1de8aecc6df1329e99/PCbuild/python.props)
identify xz 5.2.5, Zstandard 1.6.0, bzip2 1.0.8, mpdecimal 4.0.0, libffi 3.4.4,
OpenSSL 3.5.10, SQLite 3.50.4.0, Tcl/Tk 9.0.5.0 and zlib-ng 2.2.5
as Windows build inputs. These are source/default configurations, not a
claim that every installed build collected or linked every component.

- [Windows liblzma project](https://github.com/python/cpython/blob/28de0e370c679378fe11ef1de8aecc6df1329e99/PCbuild/liblzma.vcxproj)
  selects liblzma and two public-domain tuklib sources, not the command-line
  programs, GNU getopt or shell scripts. The exact
  [xz 5.2.5 COPYING](https://github.com/python/cpython-source-deps/blob/c6bc0c612605622aaef101a33a751f9de2ecc193/COPYING)
  distinguishes these license scopes. Do not equate the entire source
  archive's GPL/LGPL contents with the compiled library.
- The [Windows _zstd project](https://github.com/python/cpython/blob/28de0e370c679378fe11ef1de8aecc6df1329e99/PCbuild/_zstd.vcxproj)
  explicitly lists Zstandard 1.6.0 library sources, including dictBuilder
  [divsufsort.c](https://github.com/python/cpython-source-deps/blob/41f39d841d843224e4ba1238ff358d41b4950b27/lib/dictBuilder/divsufsort.c)
  (MIT notice, Yuta Mori),
  [xxhash.c](https://github.com/python/cpython-source-deps/blob/41f39d841d843224e4ba1238ff358d41b4950b27/lib/common/xxhash.c)
  (Yann Collet/Meta attribution), and
  [threading.c](https://github.com/python/cpython-source-deps/blob/41f39d841d843224e4ba1238ff358d41b4950b27/lib/common/threading.c)
  (Tino Reichardt attribution). For a matching redistributed _zstd
  extension, retain those applicable copyright/license notices, not merely
  the generic Zstandard root text. The Zstandard sources examined permit a
  [BSD route](https://github.com/python/cpython-source-deps/blob/41f39d841d843224e4ba1238ff358d41b4950b27/LICENSE)
  (alternative GPLv2 terms also present); the MIT component is distinct.
  Check the matching headers, actual binary build provenance and full
  applicable notices before distribution. This source review does not
  establish final static linkage, prove exhaustive header coverage, or
  authorize redistribution.

Exact wheel notice texts for defusedxml 0.7.1 ([PSF-2.0](https://github.com/tiran/defusedxml/blob/v0.7.1/LICENSE),
SHA-256 `b80ce9da8c42a1f91079627fbbe2bf27210ae108a0ffe5f077d5b08e076c24c8`)
and Jinja2 3.1.6 ([BSD-3-Clause](https://github.com/pallets/jinja/blob/3.1.6/LICENSE.txt),
SHA-256 `3b49dcee4105eb37bac10faf1be260408fe85d252b8e9df2e0979fc1e094437b`)
match their respective tagged upstream files. License-text evidence helps
classify the exact materials even where wheel metadata lacks a machine-readable
SPDX expression; preserve original wheel metadata separately.

For Certifi 2026.11.20, the inspected official sdist and wheel match both
[PyPI publication attestations](https://pypi.org/project/certifi/2026.11.20/)
for [commit bf6a485](https://github.com/certifi/python-certifi/tree/bf6a4859116b0cba96673893e394298bbe529b1f).
The `certifi-2026.11.20.tar.gz` source distribution has SHA-256
`af1cb240a8133f105aa52684a3a3258339d7f2fd0bd4e2812698ff5cf5588c4e`;
its certificate bundle and license bytes match those in the verified wheel.
When redistributing matching executable-form material, maintain recipient-facing
instructions for obtaining its corresponding MPL-covered source under
[MPL 2.0 section 3.2](https://www.mozilla.org/en-US/MPL/2.0/).
A reference in development documentation is not by itself a recipient source
delivery mechanism. Keep source availability and actual redistribution review
separate from dependency installation.

These dated findings apply to the identified exact inputs, including standalone
binary builds. They are not a complete binary SBOM, an approval of native
redistribution or of any Store package. See the [distribution audit](https://github.com/DOKOS-TAYOS/Microsoft-Store/pull/109)
for MEP-specific Windows evidence and [shared CPython findings](https://github.com/DOKOS-TAYOS/Microsoft-Store/blob/a6d09f313caffd6807c38146d0ca7d3f9c736bf7/docs/evidence/tne-tt-cp314-hacl-notice-delta-step49.json)
for TNE and TransTools provenance.

## Reproduce the inventory

In a clean activated virtual environment, install production requirements
(or requirements-dev.txt to include test dependencies):

```sh
python -m pip install -r requirements.txt -c constraints.txt
python -m pip check
python -m scripts.dependency_licenses
python -m pip inspect --local > dependency-inventory.json
python -m pip freeze > resolved-versions.txt
```

CI prints the installed license inventory. Platform markers and resolver
changes affect the result. Keep the exact resolver output and record which
license and notice files ship with each artifact before redistribution. For a
binary build, preserve the actual pip installation report (`python -m pip
install --report install-report.json ...`) together with the exact selected
wheel filenames and SHA-256 values. A version pin or installed-package list
alone does not identify a particular platform wheel or its native payload.
Keep private repository URLs and local paths out of public evidence.

## Infrastructure and external services

Python uses the [PSF license and bundled notices](https://docs.python.org/3/license.html);
SQLite is [public domain](https://www.sqlite.org/copyright.html).
[Caddy](https://github.com/caddyserver/caddy/blob/master/LICENSE) is Apache-2.0.
The Python and Caddy images also contain OS packages under separate terms,
including GPL and LGPL components. Their tags are mutable. Before distributing
wheels, executables or images, record the exact artifact digests and produce
an SBOM. Preserve copyright, license and applicable NOTICE files, including
bundled code and OS components. Provide corresponding source or a compliant
offer where required, meet applicable LGPL relinking terms, and tell recipients
how to obtain the exact MPL-covered certifi source. Review the actual contents
of both images and the Python and Caddy builds they include.
Docker Engine/Compose on Linux and Docker Desktop have different licensing terms.
GitHub Actions tooling is external to the runtime package set.
Meta and OpenAI API usage is governed by service contracts, privacy terms and fees.

No third-party source, wheels, model weights, client spreadsheets or images
are vendored in the audited source. The initial release scope is MIT-licensed
source code only. Dependencies installed separately retain their own terms.

## Dependency security

FastAPI is pinned to 0.163.2 for
[GHSA-f56c-v883-vx8r](https://github.com/fastapi/fastapi/security/advisories/GHSA-f56c-v883-vx8r).
The former python-multipart dependency was removed
([CVE-2026-53539](https://github.com/advisories/GHSA-5rvq-cxj2-64vf)).
pytest 9.0.3 fixes [GHSA-6w46-j5rx-g56g](https://github.com/advisories/GHSA-6w46-j5rx-g56g).
pip-audit found no known vulnerabilities in the resolved Linux and Windows
application and dev dependencies after that update. Run it from a separate
environment against the exact resolved requirements. Scan images separately,
including the OS and the bundled pip. See the [publication audit](PUBLICATION.md).

Reviewed: 2026-11-27.

## Updating the constraints

Use uv from a tooling environment. Change the direct pins in the requirements
files when needed, then refresh the universal constraints for Python 3.12 and
3.13. Prefer a targeted update with --upgrade-package NAME to limit churn.

~~~sh
uv pip compile --universal --python-version 3.12 requirements-dev.txt -o constraints.txt
~~~

Install with -c constraints.txt on Windows and Linux. The runtime image uses
requirements.txt with the same constraints. Review resolved versions, new
license notices and CI. The constraints pin versions across platforms.
Each platform may select a different wheel for the same version.

Dependabot tracks the direct Python manifests, Docker references and Actions.
Review its suggestions and regenerate constraints in any PR that changes the
resolution. Keep audit and formatting tools outside application requirements.

Optional model catalog selections and original weight licenses are recorded in
[AUDIO_MODELS.md](AUDIO_MODELS.md). The setup flag `--mit-weights-only` filters
the catalog by declared weight license, not the whole dependency tree.
The signal conditioning profiles use the existing optional NumPy/Silero
runtime; no new preprocessing library is required. Commercial deployment
and distribution require retaining applicable notices and reviewing native
FFmpeg components, model weights and training-data provenance separately.

The optional Gemini and Azure Speech paths use the existing HTTP client
and Python standard library. `scripts.setup_audio --decoder-only` provisions only
PyAV 18.1.1 and NumPy 2.5.5 (no ASR weights). These libraries already
appear in the optional CPU runtime; their individual licenses and native
binary review still apply. The model service has separate commercial and
data-processing terms, not an MIT redistribution license. See [audio
setup](AUDIO.md#optional-gemini-api-transcription).
