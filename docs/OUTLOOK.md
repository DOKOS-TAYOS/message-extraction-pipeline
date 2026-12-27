# Outlook import (Windows desktop development preview)

This local, user-initiated adapter uses Microsoft Graph read-only delegated
permissions and your own public-client app registration. It is not a shared
OAuth application, mailbox monitoring service, public webhook or third-party
relay. The maintainer does not receive tokens or messages. The Graph requests
are made from the user's Windows computer; the existing desktop service receives
selected messages over signed loopback JSON. No extra Python dependencies
are required.

**Pilot only:** use synthetic messages and a separate test mailbox until the
controller has reviewed its actual privacy, retention, correction/deletion,
model-provider and Microsoft API terms obligations. This feature is not a
production or legal compliance certification. Microsoft requires necessary
consent and appropriate handling of local copies and deletion; the pipeline
does not yet automate these rights or synchronize deletions from Outlook.
See [privacy](PRIVACY.md) and
[Microsoft API terms](https://learn.microsoft.com/legal/microsoft-apis/terms-of-use).
Do not use a mailbox you are not authorized to access.

## 1. Register your own Microsoft application once

Follow Microsoft's [app registration](https://learn.microsoft.com/entra/identity-platform/quickstart-register-app)
and [device authorization](https://learn.microsoft.com/entra/identity-platform/v2-oauth2-device-code)
documentation. In Microsoft Entra:

1. Create a public-client app registration in your own tenant. Choose the supported
   account type appropriate for your mailbox. For a single-tenant work/school
   registration, copy the directory (tenant) ID; for a registration that supports
   personal Microsoft accounts, use `consumers` or `common` as appropriate.
   Your organization may require an administrator to register apps or grant
   consent, or may block device-code sign-in. Do not circumvent these policies.
2. In Authentication, enable public client flows. Do not create a client secret,
   certificate or application permission for this preview.
3. Add Microsoft Graph **delegated** `Mail.Read` and `User.Read` permissions.
   The device flow requests `offline_access` for a refresh token. Mail.Read
   covers the signed-in mailbox, not just one folder; Mail.ReadBasic does not
   include message bodies. The adapter limits its actual requests to the
   dedicated folder and individually selected mail, and uses User.Read only
   to bind the saved account to its stable Graph ID. It requests neither
   Mail.ReadWrite nor Mail.Send, nor shared/application mailbox permissions.
4. Copy the application (client) ID, a GUID. There is no shared maintainer
   client ID or secret. The preview targets the ordinary public Microsoft Graph
   cloud, not sovereign/national cloud endpoints.

This setup is intentionally performed by the account owner. The supported
[Microsoft Graph permissions](https://learn.microsoft.com/graph/permissions-reference#mailread)
and authorization policies depend on the tenant and account type.

## 2. Connect and import selected test mail

In Outlook, create exactly one visible, ordinary **root-level folder** named
`MEP Orders` and place fictional order messages in it. Do not use a search
folder, an entire mailbox, forwarded customer archives or attachments.

Prepare the connected data workbooks and start the Windows desktop launcher
as described in the [desktop guide](DESKTOP.md). From the repository root:

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop
```

1. Select **Conectado**, save the desired model and **Iniciar**. Supply the
   catalog and template required by the existing connected workflow.
2. Select **Importar Outlook**. Enter your application client ID and tenant
   (or supported alias), then **Conectar**. Explicitly approve the stated
   purpose (extract fictional test orders), the actual mailbox-wide delegated
   read scope and the adapter's folder restriction before Microsoft OAuth.
   Declining or closing the confirmation starts no OAuth request.
3. Click **Abrir inicio de sesión de Microsoft** once a code appears. Verify the
   official Microsoft address in the browser, enter the displayed device code,
   sign in to your test mailbox and consent to the requested permissions.
   Only enter codes requested by your own open launcher. Never send a device
   code to another person. The app does not collect your Microsoft password.
4. Select **Ver carpeta** and affirmatively authorize the purpose of the
   preview before any refresh or folder request, even with a cached token.
   Only the most recent 50 messages in the dedicated folder are listed
   (sender, subject and received date, not message body). Declining or closing
   does not request the folder.
5. Select the intended messages and **Importar selección**. Review the
   confirmation of data processing, then import. Open the main operator panel
   to review proposals. The connector fetches only the selected plain-text
   unique bodies and sender/timestamp/immutable ID; it does not fetch files,
   quoted full conversation bodies, or send or mark mail as read.

An accepted import count includes previously imported messages. Stable
mailbox-scoped immutable IDs and the existing durable inbox deduplicate a
retried selection; a message moved outside the folder before import is
rejected. If a batch is interrupted, select the same messages again. The
adapter never moves or deletes mail: move already handled test messages out
of the dedicated folder yourself if you want to expose older entries. It
does not automatically poll or paginate beyond the 50-message preview.
Restarting or changing the active connected session requires closing and
reopening this dialog. An in-flight provider request cannot be recalled.
The confirmations are scope disclosures and operator choices, not proof of
noncustomer consent, downstream rights or automated data deletion.

The configured model may be local or cloud; a pending job could use a different
model after a service restart. Cloud providers may charge you or process data
outside your computer. Use a local model for synthetic tests where possible,
and use only fictional messages in this pilot. A real-data edition requires
separate review and controls.
The existing deterministic checks and human review remain enabled.

## 3. Disconnect and maintain

The refresh token and registration/account binding are saved with current-user
Windows DPAPI in `%LOCALAPPDATA%\MessageExtractionPipeline\Desktop\outlook-state.bin`.
Access tokens are held in memory and refreshed on demand. No mailbox cache,
OAuth token, message content or password is deliberately printed or copied to
plaintext configuration files by this adapter. Headers are displayed only
in memory before selection; imported data is stored in the separate connected
database according to the existing pipeline's storage behavior. DPAPI protects
the credential file, not database contents, logs, catalogs or exports.

Choose **Desconectar** to delete the local token cache. Revoke the delegated
app authorization in the Microsoft account/Entra portal if appropriate.
Disconnecting or uninstalling is not an automatic erasure of previously
imported records; review and implement retention, correction, erasure and
backup procedures before any real-data deployment. In a dedicated synthetic
pilot, stop the app and dispose of the test data once no longer needed.

If device authorization is blocked or expires, confirm your tenant policy
and registration rather than retrying indefinitely. If the folder is not
found, confirm its exact name and root location. If a selected message was
moved, refresh the preview. If the local service stops, restart connected mode
and retry from the preview. No automatic retry of throttled requests, cloud
forwarding or credential transfers to arbitrary endpoints is introduced.

The implementation uses bounded, non-redirecting Graph requests and a narrow
device/refresh flow using the existing HTTP client, not a general-purpose OAuth
SDK. All current adapter tests use mocked Microsoft responses and synthetic
local input; real Microsoft sign-in, a live test mailbox, visual Windows UI
and Microsoft Store packaging remain pending.

## Why Telegram is deferred

The current [Telegram content licensing terms](https://telegram.org/tos/content-licensing)
place broad limitations on AI-related use of platform data and describe narrowly
scoped exceptions. Its [bot developer terms](https://telegram.org/tos/bot-developers)
also require specific data handling and user consent. The mere ability to poll
the Bot API without hosting a webhook is not a permission to process messages
with AI. No Telegram connector is included until the applicable permission,
consent and deletion requirements can be settled for the intended use case.
