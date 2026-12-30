# Upstream desktop boundary and distribution gates

Tracked by [issue #48](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/issues/48).
The Windows launcher is a development preview, not a signed Microsoft Store
distribution or a certification of compliance or extraction quality.

## Repository responsibilities

| Upstream (this project) | Distribution repository (future work) |
| --- | --- |
| Source normalization, provider adapters, masking, task logic, deterministic validation, queue, review, exports and durable accounting | Pin an explicitly reviewed upstream release/commit and reproduce its exact build |
| Per-user settings, secret storage, desktop runtime, start/stop/restart, demo/connected and inference profile selection | App-specific package identity, version, executable launcher, resources, installer/update/uninstall behavior |
| Optional integrations, authentication and boundaries: signed JSON; Outlook pilot; user-selected EML; official WhatsApp pilot, including optional speech | Package the upstream app without duplicating business or provider code; preserve writable state and release resources |
| Documentation, synthetic regression, connector tests and source-level dependency/license inventory | Windows package-level acceptance, signing, notices/SBOM, accurate privacy disclosure, submission and Store certification |

The current reusable desktop seams are `app/desktop_state.py` (validated
schema and protected storage), `app/desktop_service.py` (loopback lifecycle
and webhook isolation), `integrations/local_ingress.py` (signed local
submission), `app/sources.py` (integration contract), and the existing
`Settings`, inference profiles, worker, output and module boundary. Tk
presentation lives in `scripts/desktop.py` and separate dialogs. No provider
credentials or external service endpoints are supplied by the distribution
repository. Extract a shared desktop package only when a second actual app
proves which interfaces are reusable; do not copy/fork the extraction engine
or generalize module schemas prematurely. Preserve the [modular development
contract](MODULAR_DEVELOPMENT.md) and server installations.

A package must keep executable resources separate from writable configuration,
catalogs, databases, exports and logs. The launcher currently uses the
signed-in user's `%LOCALAPPDATA%\MessageExtractionPipeline\Desktop` directory,
not its installation directory; verify that this remains accessible and
persistent under the actual package identity and Windows lifecycle. There
is no service account, maintainer endpoint, automatic tunnel or paid probe.
The user supplies any inference, speech, mailbox and Meta credentials and
external services. A third-party local model/runtime or tunnel is separately
obtained and not silently installed or bundled.

The optional source launcher `--local-only` / `main(local_only=True)`
provides a separate keyless configuration boundary for evaluating a narrower
distribution. It preserves the ordinary launcher and has a distinct state/data
directory. External credential and profile rejection occurs at persistence and
service startup, not only UI presentation. The distribution repository must
choose and pin the reviewed launch path explicitly; no change to the historic
diagnostic recipe or package eligibility is implied. Local-only is not an OS
network sandbox or a complete data-purpose/deletion policy. Validate real local
inference and the installed experience separately, not just the offline demo.

## User data and offboarding

Read [privacy](PRIVACY.md) and the integration-specific guides before use
with personal data. Imported mail and messages, identifiers, voice transcripts,
review records, catalogs, operator-generated exports, logs and backups may
contain personal or business data; DPAPI does not encrypt these files.
Only configured user-owned external providers receive the intended network
requests. The Outlook token is distinct from Meta and inference credentials;
EML import does not contact the mail provider. Telegram is deferred; direct
Gmail OAuth is deferred. WhatsApp requires a user-owned HTTPS delivery
intermediary; remote speech can expose original voice data. Read the actual
terms and obtain any required app reviews, permissions or processing
agreements before real-data deployments.

The operator panel exports reviewed order snapshots, not a full data-subject
access or erasure utility. The existing maintenance CLI accepts an explicit
data directory. For a synthetic connected installation only, from the
checkout while the launcher is stopped, check integrity:

```powershell
$data = Join-Path $env:LOCALAPPDATA "MessageExtractionPipeline\Desktop\connected"
.\.venv\Scripts\python.exe -m scripts.maintenance --data "$data" integrity-check
```

The expected result is `SQLite integrity check: ok`. Use the separate
`demo` directory for demo data. For authorized retention and backup
operations follow [OPERATIONS.md](OPERATIONS.md) with the explicit
`--data` path. The resolved-text purge is limited to resolved bodies and
associated outputs; it does not erase all customer identity, order rows,
unresolved messages, exports, external mail, remote provider data, or
backups. Do not edit SQLite rows manually to implement a deletion request.

Before offboarding, stop the app and external tunnel, revoke each applicable
provider credential/consent outside the app, and inventory local and external
copies. Export or retain only what is required under the controller's actual
policy. For a disposable synthetic pilot, after stopping the launcher,
verify the state path and dispose of the pilot data, downloads and test
credentials when no longer needed. Uninstall, disconnect or deleting an
encrypted credential file is not full data erasure or external revocation.
Real-data deletion, correction, access and portability procedures remain a
production gate; the software does not automate them comprehensively.

## Lessons for any frozen Windows distribution

These checks apply to a standalone frozen desktop build as well as a Store
package. They do not change the normal source, native service, virtual
environment or Docker deployment. The existing source CI tests Python 3.12
and 3.13 on Windows and Linux; successful installation or freezing with a
newer interpreter is not evidence that the full source regression suite or
user workflows support it.

- Build using a dedicated environment with exact interpreter and wheel
  identities. Bound the process environment and dependency search paths;
  avoid collecting DLLs from unrelated applications or tools on the host.
  Record actual collected-file origins and hashes. Do not change global
  PATH, system trust or application-control policies to make a build pass.
- Separate installed analysis/build-only tools from material actually
  collected into the binary. Inspect both loose payload files and compressed
  application archives. An installed package, hidden import or license
  roster is not proof of runtime inclusion; absence from the loose tree is
  not proof of exclusion. Preserve necessary runtime hooks and test any
  altered collection boundary with the real application.
- Review native imports and provider exports separately from Python package
  metadata. Static symbol compatibility is not proof of runtime loading or
  behavior. Check dynamic loader paths, platform-supplied libraries and
  actual loaded-module origins on a clean supported Windows target before
  adopting a different runtime provider. Preserve original third-party
  artifacts and distinguish any explicitly reviewed binary modification.
- Bind license, attribution and SBOM evidence to the exact final payload.
  Preserve the Windows CPython license and applicable native notices; an
  open-source application license does not relicense proprietary runtime
  components. Separate build-tool licensing from the specific rights of a
  generated executable. See [dependencies](DEPENDENCIES.md) for wheel,
  platform-specific and covered-source review. No actual provider replacement
  or redistribution approval follows from these checks.

## Distribution acceptance checklist

- Run the full regression, license inventory and security workflows at the
  exact upstream commit; review concurrent changes and the existing model
  preservation gates. Do not infer real-model quality from synthetic tests.
- On actual clean Windows systems and a standard non-admin account, check
  first launch/demo/offline mode, connected workbook selection, paths,
  DPAPI, save/restart, profile switches, limits and optional connector
  activation/deactivation. Test absent runtimes, corrupted settings, port
  conflicts, recovery and local-only panel protection. Verify UI visibility
  and accessibility with normal display scaling.
- Test package install, relaunch after reboot, upgrade with existing
  encrypted settings/data, uninstall behavior, no unexpected data loss,
  and documented rollback limits. No older application may consume a
  database containing pending audio work. Preserve user data only as
  intended and disclose persistence/removal behavior.
- Independently validate each selected authorized live provider in a
  synthetic pilot, including consent, errors, revocation and no unintended
  remote processing. The app does not bundle externally licensed models
  or a production tunnel.
- Build a distribution-specific third-party inventory and include applicable
  license texts/notices and source availability. Review the exact bundled
  Python, Tcl/Tk, native wheels, certifi MPL obligations, time-zone data,
  platform artifacts and any added redistributable runtime. Use
  [DEPENDENCIES.md](DEPENDENCIES.md); the source license inventory alone
  does not certify the packaged binary. Optional speech weights and native
  runtime remain external to the initial package.
- Prepare an accurate public-facing privacy notice, verify current Microsoft
  Store rules and the package's applicable capabilities, distribution,
  external service fees and permissions. Review provider-specific terms and
  legal requirements with the actual deployment/controller before real use.
  Do not claim certification or submit until these gates are satisfied.

There is no production installer or Store submission in this upstream
increment. Any future Store recipe must keep the original MIT application
free and disclose independently charged external services.
