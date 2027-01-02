# Per-user Windows desktop launcher (development preview)

The desktop launcher is an alternative to the existing administrator-installed
Windows startup task, not a replacement or upgrade of that service. It runs
under the signed-in user and hosts the existing operator panel locally. No
administrator rights, maintainer account, hosted API, public IP, or relay is
needed. The launcher is still a source-checkout preview; it is not a signed
Microsoft Store package and the native Windows UI still needs acceptance
testing.

## Start and try the offline demo

Use a normal x64 Windows Python 3.12 or 3.13 installation including Tcl/Tk,
and the virtual environment prepared in the
[README](../README.md#download-and-install). From the repository root:

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop
```

1. On first launch the application creates a private, per-user configuration.
   The default is **Demostración**, with a local profile. No AI endpoint is
   contacted in demo mode.
2. Select **Iniciar** and wait for the service address, then select **Abrir
   panel**. Open **Credenciales locales** to find the operator user and password.
   Use them to sign in at `http://127.0.0.1:8765`.
3. Try fictional messages and manual review in the browser as described in the
   README. A separate demo catalog and template are generated only in demo data.
4. Select **Detener** to terminate the loopback service gracefully. Closing the
   launcher also stops it. A restart waits for the previous worker to finish;
   this can take time if an inference is outstanding.

The launcher keeps at most one instance per user's state directory. Port
8765 must be available (also 8766 when WhatsApp is enabled). The launcher
installs no proxy, firewall changes, elevated task or automatic boot service. The existing native installer uses its own state
and port and is unchanged.

## Separate keyless local preview

For evaluation of a narrower distribution configuration, run:

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop --local-only
```

This uses `%LOCALAPPDATA%\MessageExtractionPipeline\DesktopLocalOnly` for
configuration and data, independently of the ordinary launcher. Do not copy
the ordinary encrypted snapshot into this directory. The same ports are used;
stop one launcher before starting the other. The restricted launch accepts only
an unauthenticated loopback llama-server profile, retains demo/connected mode,
manual review, signed local JSON, file-based EML and exports. It rejects saved
cloud profiles (even inactive), provider keys, WhatsApp and audio configurations;
Outlook, WhatsApp and audio dialogs are unavailable. Locally generated panel
and ingress secrets are still used. The runtime and model remain separately
provisioned, and the launcher does not prove that the local runtime never
contacts other services. This optional development configuration is not a
production privacy or Store eligibility guarantee; use synthetic fixtures only
until the independent release gates are resolved. It does not change the default
launcher or server deployment.

## Separate connected text pilot (source development only)

The experimental `python -m scripts.desktop --connected-pilot` launcher uses
`%LOCALAPPDATA%/MessageExtractionPipeline/DesktopConnectedPilot`. It does not
replace the ordinary desktop or the keyless local preview. The initial demo
still performs no inference. Connected mode supports loopback llama.cpp or
the approved OpenAI Responses endpoints, signed desktop JSON/EML imports and
optional inbound WhatsApp text. No Outlook access, audio, alternate model,
automatic acceptance or other cloud provider is available in this variant.

**Synthetic data only until connected acceptance and recipient/privacy review.**
The OpenAI session requires positive daily/monthly call limits and a new
explicit authorization before start (including restart). That authorization
covers current enabled sources, pending messages in the same workspace,
order context and relevant catalog information. The scoped worker ignores
environment proxy/certificate overrides; redirects remain disabled. It is not
consent from message senders or a determination of compliance. The existing per-source
import/WhatsApp consent and authentication checks still apply.

Each recipient/source configuration has its own connected data folder,
database, orders, captured context, usage history and exports. The opaque
folder identity is derived using a versioned PBKDF2-HMAC-SHA256 with 600,000
iterations and a private salt from the protected per-user state, binding the
active provider, endpoint, model, credential and enabled Meta source configuration. Changing
any of these can select a different folder; returning to the same exact
configuration reopens the prior one. No automatic transfer or merge occurs.
The data-folder button opens the folder for the **saved** configuration,
which may be pending restart. Put the synthetic catalog.xlsx and template.xlsx
in each folder explicitly, not the old shared connected folder. Budget limits
are per workspace, not a global monetary or cross-workspace cap.

An empty SQLite database is bound transactionally to the workspace. Older,
unbound or differently bound databases are rejected before migration;
copying a database to another folder does not authorize it. The worker
validates settings and workspace binding before claiming a job. This is
protection against accidental cross-profile dispatch within the trusted
desktop/application data model, not an authentication boundary against an
attacker who can edit the protected configuration or database.

The existing generic backup/restore and ordinary launcher must not be used
to migrate scoped pilot databases; recovery and explicit scope-preserving
backup/export need dedicated acceptance before production. Preserve the
protected state and all workspaces. Do not copy real correspondence, enable
a live public webhook, or send paid requests as part of source/mock tests.

## Configure and switch inference profiles

The desktop control provides two independent persistent slots: **Local**
(`llama_cpp`) and **Nube** (OpenAI, Anthropic, Azure OpenAI/Foundry v1 or
compatible HTTPS Chat Completions). The existing provider validation is
reused; see [configuration](CONFIGURATION.md#ai-provider) for supported
endpoint formats and model requirements. The desktop preview does not support the experimental Copilot gateway.
Optional audio uses a separate configuration described below.

- For local use, obtain a suitable licensed GGUF model and start a trusted
  loopback llama-server yourself as explained in the configuration guide.
  Enter your actual model alias and loopback API URL. No model is downloaded
  or bundled by this launcher.
- For cloud use, create a provider account and API key yourself. Enter your
  enabled model identifier, provider endpoint and key. Anthropic uses a fixed
  endpoint, so leave the URL empty; OpenAI uses the approved standard or EU
  URL. A compatible HTTPS endpoint or Azure endpoint must be entered
  explicitly. Use a provider account with your own spending limits. No paid
  probe is made to validate the key, model availability or connection.
- Set an optional alternative model and timeout. The alternative model is
  within the same provider; there is no automatic cloud failover.
- Select the desired mode and profile and click **Guardar perfil y modo**.
  The cloud selection requires explicit confirmation. Leave the key entry
  empty to retain a previously saved key for the same provider and endpoint.
  A changed provider or endpoint never silently receives the previous key.
  The interface does not display saved API keys.
- Click **Reiniciar** if the service is running, or **Iniciar** if stopped.
  Unsaved form edits are not used. The existing service continues with its
  original mode and profile until a full restart, even if the configuration
  is saved while it runs.

The demo never calls inference, including when a cloud profile is selected.
Connected mode can incur external provider costs at the user's expense.
The **Límites de IA** dialog configures durable daily/monthly call and token
limits (not monetary caps). Also configure budgets directly with your provider.
Local inference needs the
user's hardware and separately provisioned runtime/model.

## Use connected mode with an authenticated JSON adapter

The preview supports the existing signed JSON ingestion contract, without
deploying a public endpoint. In the launcher select **Carpeta de datos
conectados** and place your own `catalog.xlsx` and `template.xlsx` there
using the repository's [default Excel mapping](EXCEL.md). The launcher will
not seed or replace connected data with demo workbooks.

Select **Conectado**, save the chosen inference profile and restart. In the
**Credenciales locales** dialog, find the endpoint
`http://127.0.0.1:8765/ingest/desktop` and the generated private HMAC secret.
Use these only in a trusted local adapter that follows the
[existing JSON contract](EXTENDING.md#email-or-any-other-source). Preserve
provider message IDs and advance connector cursors only after acceptance.
The HMAC key is distinct from your provider API key and operator password.

Real messages require a supervised pilot and human review. Keep auto-accept
off (it is disabled in this launcher). The preview does **not** implement
direct Gmail API, Telegram onboarding or automatic Outlook polling.
The optional WhatsApp receiver requires an independently configured Meta
app and HTTPS endpoint; the launcher does not provide an external relay.
To use the existing server deployment, follow its own instructions rather
than moving its configuration or database to this launcher.

## Optional Outlook import preview

With connected mode running, select **Importar Outlook** to connect your own
Microsoft app registration and import individually selected fictional messages
from the dedicated folder. Confirm the stated order purpose before OAuth and
before each folder preview, even if a cached refresh token exists. No webhook or public endpoint is required. Follow the
[Outlook pilot guide](OUTLOOK.md) for permissions, consent, data-retention
limitations, disconnect and troubleshooting. There is no automated mailbox
monitor or production certification.

## Import downloaded email files (Gmail and other providers)

With connected mode running, select **Importar correo (.eml)**. Enter a
stable mailbox alias after confirming the local read for fictional order
extraction, select local EML files, preview their sender and subject and
explicitly select and confirm the messages to import. Both mail dialogs
require a fresh dialog after a service restart or active profile change. There is no email
provider API, credential or registration requirement for this path.
See the [local file import guide](EMAIL_FILES.md) for the Gmail download
steps, MIME limits, deduplication and privacy considerations.

## Optional WhatsApp Business receiver

Select **WhatsApp Business**, supply the user-owned Meta test
phone ID and app secret, and save. Restart connected mode. Only then is a
second loopback listener opened at `http://127.0.0.1:8766/webhook`. The
panel and JSON ingress are not accessible on that port. Connect your own
external HTTPS tunnel to that port only, never 8765. See the [WhatsApp desktop
pilot guide](WHATSAPP_DESKTOP.md) for steps, account permissions, isolation,
data-processing and operating limitations.

## Optional audio and usage limits

Use **Audio de WhatsApp** to configure an independently provisioned local
speech runtime or explicitly opt in to remote speech. Use **Límites de IA**
to configure the existing daily and monthly call/token accounting. Both
settings persist and take effect only at the next service start. See the
[desktop options guide](DESKTOP_OPTIONS.md) for runtime provisioning,
credentials, privacy, costs and usage semantics.

## Persistence, credentials and troubleshooting

State lives under `%LOCALAPPDATA%\MessageExtractionPipeline\Desktop`:

| Location | Purpose |
| --- | --- |
| `desktop-state.bin` | Versioned settings, profile keys, operator authentication, HMAC secret, limits and optional Meta/speech settings, protected together with current-user Windows DPAPI. |
| `outlook-state.bin` | Optional encrypted Outlook client, tenant, account binding and refresh token. |
| `demo\` | Synthetic demo workbooks, database and logs. |
| `connected\` | User-supplied workbooks, separate database, exports and logs. |
| `desktop.lock` | Single-instance lock, released when the launcher exits. |

DPAPI relies on the user's Windows credentials and normally the same
computer. There is no plaintext fallback or machine-wide decryption scope.
Keep backups of business data and retain original provider credentials;
a copied encrypted settings file is not a portable backup of the keys.
Applications running as the same user may access that user's data, and this
does **not** encrypt the SQLite database, workbooks or logs. Follow the
[privacy and retention guidance](PRIVACY.md). Do not share the configuration
directory, credentials, or raw customer data. No secrets are put in command
arguments or the provider profile JSON files of the server deployment.

If encryption or validation fails, the launcher reports a startup error and
stops without automatically resetting the protected settings. Close the app
before attempting recovery. Use the directory for the affected variant:
`Desktop` or `DesktopLocalOnly`. Restore a known-valid encrypted
`desktop-state.bin` from the same Windows user and compatible variant, or,
only if you intentionally want to reconfigure from scratch, move the existing
encrypted file to a private, non-overwriting backup location and relaunch.
A new snapshot starts in offline demo mode with new operator and HMAC secrets;
the previous credentials and settings are not recovered. Reconfigure any
authorized connected sources to use the new credentials. Do not remove the
`demo` or `connected` directories; their data is independent of the settings.
If the single-instance lock is unavailable, close the other instance before
retrying; do not delete the lock file while an instance is running.
If the service fails to start, check port 8765
(and 8766 when WhatsApp is enabled), the connected files and `logs\desktop.log` in the corresponding data directory.
Stop the launcher before replacing workbooks, copying databases or erasing
data. The persistent service and its installer remain separate.

The new launcher uses the existing Python dependencies and standard-library
Tk/ctypes. A future Store package must deliberately include and verify the
runtime and Tcl/Tk resources and their applicable third-party notices.
The Windows DPAPI round-trip is covered by a Windows-only regression test;
the desktop UI and packaged runtime need real Windows acceptance testing
before a Store submission. See the [upstream distribution boundary and acceptance checklist](DESKTOP_DISTRIBUTION.md).
