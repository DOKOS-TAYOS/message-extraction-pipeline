# Native Windows deployment

Run Message Extraction Pipeline on a dedicated, always-on Windows PC. The
graphical installer sets up native Python and a local startup task. Your
configuration and order data stay in a private folder on that PC. Caddy is
optional and is only needed for inbound webhooks from outside the PC.

**Pilot status:** the EXE has passed isolated Windows CI, but is not signed
with Authenticode. Before installation, confirm that your PC's application
control policy allows the installer and its components. A signature is not
currently part of the build. If the administrator requires one, postpone
installation until an approved build is available. Do not disable or bypass
security controls.

## 1. Prepare your settings

Use a supported, updated x64 Windows PC, an administrator account for setup
and an internet connection for downloading the pinned Python packages. Create
a private folder such as `C:\Private\setup` with these files.

```text
setup/
  .env
  pipeline.toml         (optional)
  instructions.txt     (optional)
  config/mapping.json  (optional)
  data/catalog.xlsx
  data/template.xlsx   (required for Excel output)
```

Copy [the environment example](../.env.example) to `.env` and
[the TOML example](../config/pipeline.example.toml) to `pipeline.toml` if you
want TOML overrides. Windows Explorer may hide extensions, so confirm the names
are exactly `.env` and `pipeline.toml`.
[Runtime configuration](CONFIGURATION.md) explains the settings, provider keys
and outputs. Keep `AUTO_ACCEPT=0` until you have tested your configuration.
Use `DEMO_MODE=0` for real orders and independent passwords and secrets. Keep
the original setup folder private after installation.

For a local rehearsal with synthetic data, use the
[local demo](INSTALLATION.md#local-development-or-trial-no-api-calls), reuse
its sample catalog and template, and set `DEMO_MODE=1` in the rehearsal
configuration. Leave HTTPS unchecked for a demo.

## 2. Run the installer

Obtain the pilot EXE from a successful [Windows installer workflow run](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/workflows/windows-installer.yml) for the desired commit, or ask the maintainer to build it using section 5. CI artifacts expire; they are not permanent releases. Verify the SHA-256 against a checksum supplied through a trusted channel before running the file. A checksum confirms file integrity, not publisher identity or policy approval.

1. Open `MessageExtractionPipeline-<version>-x64.exe` from your maintainer
   and approve the Windows administrator prompt if permitted by your PC's policy.
2. Select your private setup folder. Leave **Enable Caddy HTTPS** unchecked
   unless you have prepared the DNS and network requirements below. Existing
   installations reuse their saved configuration and ingress choices.
3. Wait for the installer to check that the application responds. Open
   **Message Extraction Pipeline** in the Start menu or visit
   <http://127.0.0.1:8000/>. Sign in with the operator credentials from `.env`.

The EXE installs the bundled official Python 3.14 and creates a virtual
environment under Program Files for the pipeline. The scheduled application task
starts at Windows boot as LocalService. Its launcher retries an unexpected
application exit up to three times. Sign-in is only needed to use the local panel.
It listens on 127.0.0.1:8000. Database, configuration and catalog are at
`%ProgramData%\MessageExtractionPipeline`. Keep the PC connected to power
and configure Windows to remain awake when it needs to receive requests.

The optional [WhatsApp audio module](AUDIO.md) is not part of the default
installation. For a pilot, provision a separate supported all-users Python
3.12/3.13/3.14 environment in a private administrator-controlled directory.
Both the base Python installation and its audio virtual environment must
live outside the replaceable `release-a` and `release-b` directories; a
venv created from a bundled release interpreter can break on an update.
Give LocalService read/execute access, not write access, to the base
interpreter, audio runtime and model files. Do not put executable audio
dependencies in the application-writable `data` directory. The audio
setup deliberately creates a private directory using `mode=0o700`.
On Windows Python 3.13+, this also restricts its DACL to the installing
user and administrators (see [Python mkdir documentation](https://docs.python.org/3.14/library/os.html#os.mkdir)).
After successful provisioning, an administrator must explicitly authorize
LocalService on that fresh runtime and its contents, not just its parent.
For a dedicated, newly provisioned runtime under a trusted protected parent,
run the following in elevated PowerShell, replacing the path with the
actual runtime path. Inspect the tree first; do not apply this recursively
to an existing/shared directory or a tree containing reparse points.

```powershell
$Runtime = 'C:\Program Files\MEP Audio\runtime'
icacls.exe $Runtime /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)RX'
if ($LASTEXITCODE) { throw 'Audio runtime ACL failed' }
icacls.exe (Join-Path $Runtime '*') /reset /T /Q
if ($LASTEXITCODE) { throw 'Audio runtime inherited ACL failed' }
```

Verify that no standard-user or NetworkService grants remain and that
LocalService can read/execute but cannot modify the interpreter or model
files. The independent base Python also needs trusted read/execute access.
Keep the existing app runtime unchanged and configure audio only after testing
the ordinary text workflow. The isolated Windows installer CI now
includes a synthetic local contrast probe running as LocalService before
and after an application update; the new probe must pass before claiming
that deployment path is qualified. Audio remains operator-provisioned,
and the uninstaller does not remove a separately provisioned runtime.

### PowerShell installation for administrators

Run Windows PowerShell 5.1 as administrator in a clean, trusted checkout.
Use an all-users x64 Python 3.12, 3.13 or 3.14 under Program Files. Use an
[official Caddy binary](https://caddyserver.com/docs/install) verified against
its publisher's release checksum if you need HTTPS.

```powershell
.\deployment\windows\install.ps1 `
    -PythonExe 'C:\Program Files\Python314\python.exe' `
    -ConfigDirectory 'C:\Private\setup'
```

Add `-CaddyExe 'C:\Tools\caddy.exe'` for public HTTPS. The optional
`-PublicJson @('sales_email')` enables only that configured, authenticated JSON
bridge. Use `-PublicJson @()` to clear the public JSON list and `-DisableCaddy`
to remove the proxy and its rule on an update. Omitted ingress options retain
the current choices on an update. A signed local JSON adapter can simply use
loopback. See [integration contracts](EXTENDING.md).

## 3. Set up HTTPS only for external webhooks

1. Confirm with your ISP that inbound IPv4 is publicly reachable without
   carrier-grade NAT. Reserve a LAN address for the PC.
2. Set `DOMAIN` in `.env` to an exact DNS hostname such as
   `pedidos.example.com`. Point its A record at your public IP. For a dynamic
   address, use the router's built-in DynDNS client when available. An
   [OVHcloud DynHost login](https://docs.ovhcloud.com/es/guides/web-cloud/domains/dns-dynhost)
   can be scoped to one hostname. Publish an AAAA record only after separately
   configuring and verifying IPv6 access.
3. On the router, forward TCP 80 and 443 to the PC. Keep port 8000, RDP,
   router administration and llama-server off the public network. Keep the
   Windows firewall on. Setup creates a TCP 80/443 inbound rule limited to
   the installed Caddy executable, and enables it after Caddy is listening.
4. From another network, verify the certificate and confirm `/`,
   `/api/v1/orders`, `/ready` and `/status` return 404. Verify WhatsApp
   with a Meta test account as described in [WHATSAPP.md](WHATSAPP.md).
   Test explicitly exposed JSON bridges with synthetic signed requests.

Caddy starts as NetworkService, with its own certificate and log directory.
Its admin API is disabled. The generated Caddyfile forwards WhatsApp GET/POST
at `/webhook` and POST for explicitly selected JSON sources. HTTPS requests
for other paths or methods return 404. HTTP is used for automatic HTTPS
redirection and certificate validation. The panel and operator API stay on
loopback, SQLite has no network listener, and local AI must bind to loopback.
Caddy issues and renews certificates when DNS and inbound connectivity are
in place.

## 4. Operate, update or uninstall

The example uses Windows PowerShell as administrator and the installed copy
of the maintenance script. For a script-only installation, use the copy under
`deployment\windows` in the checkout.

```powershell
$status = "$env:ProgramFiles\MessageExtractionPipeline Setup\status.ps1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $status
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $status -Action Stop
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $status -Action Start
```

Use `Restart` after editing `.env`, `pipeline.toml` or the task instructions.
Use setup again if the hostname or public allowlist changes, so setup can
regenerate and validate the Caddyfile. Use `Stop` before a planned shutdown
or offline backup. It disables the startup tasks and ingress, then allows the
application to finish its work. Use `Start` to resume automatic boot startup.
The wait can be longer for slow models. An unexpected power loss is handled
by SQLite and the worker's recovery on next startup.

Back up the protected state before updating. See the
[backup and restore guide](OPERATIONS.md#optional-encrypted-database-backups)
for a consistent SQLite snapshot. To
update, run the newer EXE, or run `install.ps1` from a newer clean checkout.
Setup stages a second runtime while the first is running. It switches the
tasks only after staging and validation, checks readiness, and restores the
previous task definitions when activation fails. On an interruption, rerun
setup to recover the previous task definitions before retrying. Setup never
replaces existing configuration, catalogs or order data. If a configuration
edit caused the failure, correct it or restore your previous files first.
Existing pilot installs can use this path. Their first proxy restart under
the new identity may need to obtain a new TLS certificate.

To remove the program, use **Settings → Apps → Installed apps → Message
Extraction Pipeline → Uninstall**. Script-only installs can use
`deployment\windows\unregister.ps1 -RemoveProgram` from an elevated shell.
This stops and removes the app and proxy tasks, removes their firewall rule
and deletes the installed runtime. Configuration, orders, catalogs and any
Python you installed independently remain. A subsequent setup can use the preserved
state. Use your backup and retention policy if you also intend to erase data.

### Troubleshooting

| Symptom | Check |
| --- | --- |
| Windows blocks the EXE before the wizard opens | Ask the administrator to inspect Code Integrity events (for example 3077 or 3033). An unsigned installer may be disallowed. No installation has taken place if execution was blocked at launch. Do not bypass the policy; obtain an approved build or use an authorized test environment. |
| The wizard stops | Open `%ProgramFiles%\MessageExtractionPipeline Setup\diagnostics\setup.log` as administrator. Check internet access to PyPI, the private setup files, and whether port 8000 is free. |
| The panel fails to start | Run `status.ps1` and check `%ProgramData%\MessageExtractionPipeline\data\logs\operations.log`. Verify settings, catalog and mapping. |
| The webhook is unreachable | Check DNS, ISP reachability, forwarding, Windows firewall and `%ProgramData%\MessageExtractionPipeline\proxy\caddy.log`. Local readiness does not validate the public certificate. |
| Local AI does not answer | Start llama-server separately and check its loopback URL and model alias in [CONFIGURATION.md](CONFIGURATION.md). If a verified binary is blocked by Windows app control, ask the PC administrator for an approved binary or policy. |

Keep logs private. LocalService and NetworkService are shared Windows system
identities. This deployment is intended for a dedicated trusted PC where
administrators control the installed services.

## 5. Build and verify

From a clean checkout, build with Windows PowerShell:

```powershell
.\deployment\windows\build-installer.ps1 -Version '0.1.0'
```

The version labels the EXE. The script packages an allowlist from the Git
index, independent of local settings and data. It verifies pinned SHA-256
values for the official [Python package](https://www.nuget.org/packages/python/3.14.10),
[Caddy](https://github.com/caddyserver/caddy/releases/tag/v2.11.9) and
[Inno Setup](https://jrsoftware.org/inno-setup/downloads), plus Authenticode
for the Python executable and Inno installer. Use `-ISCC` to supply a trusted existing
Inno Setup compiler. The output and its printed hash are for
`dist\MessageExtractionPipeline-<version>-x64.exe`. Use the applicable
[Inno Setup license](https://jrsoftware.org/inno-setup/purchase) and your
code-signing process for commercial distribution.

The Windows installer workflow runs an isolated installation, checks the
running task and permissions, exercises recovery and removal with synthetic
orders, including rejection of invalid staged configuration without stopping
the active release, and retains the pilot EXE as a short-lived build artifact. Local
tests can exercise real Caddy and llama-server with `MEP_TEST_CADDY`,
`MEP_TEST_LLAMA` and `MEP_TEST_GGUF` pointing to verified files. These
tests use only loopback. Before a production pilot, verify boot before login
on the target PC and verify certificate issuance and inbound reachability
using approved DNS and a separate network. Production Meta and cloud AI
credentials are separate from installer testing. See the [verification record](VERIFICATION.md#native-windows-pilot-verification) and the [acceptance checklist](INSTALLATION.md#before-switching-to-real-messages).
