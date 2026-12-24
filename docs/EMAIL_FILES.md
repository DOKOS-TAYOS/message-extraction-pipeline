# Local email-file import (Gmail and other mail clients)

The Windows desktop development preview accepts explicitly selected EML
files downloaded by the user. It works without a Google/Microsoft developer
registration, OAuth client, API key, public endpoint or mail-server connection.
No new Python dependency or maintainer-operated infrastructure is required.
The same offline parser is independent of the desktop UI and can be reused by
other frontends.

## Import fictional mail from Gmail

1. In Gmail on a computer, open a fictional order message. In its message menu,
   select **Download message** to save an EML file; see
   [Gmail's instructions](https://support.google.com/mail/answer/9261412).
   For other providers, use their normal EML export if available.
2. Prepare the separate connected catalog and template and configure the local
   model as in the [desktop guide](DESKTOP.md). Start the launcher:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.desktop
   ```

3. Start **Conectado** and select **Importar correo (.eml)**. Before selecting
   files, explicitly confirm the local header/body read for fictional order
   extraction. Declining or closing the confirmation does not open the file
   picker or parse any file. Enter a stable
   alias for your source mailbox, for example `orders@example.test`. Use the
   same alias each time for that mailbox and different aliases for different
   mailboxes. The alias is not a login, and the adapter cannot verify it.
   Select up to 20 files, each no larger than 2 MiB.
4. Review the filenames, senders and subjects that appear. If any file is
   unsupported, the batch is not submitted; remove that file and retry.
   Highlight only the intended test emails, select **Importar selección**,
   and explicitly confirm processing. Open the operator panel and review
   the resulting proposals. Accepted counts include duplicate submissions.
   Preview and import are bound to the active connected session; if it stops
   or changes, close and reopen the dialog. An already-started operation
   cannot be recalled, and the control is not a data-subject permission
   record, real-data detector, downstream authorization or deletion mechanism.

Only a supported nonempty plain-text message body, the sender and the
original timezone-bearing Date header are imported. HTML, attachments
(including forwarded EML attachments), remote images and links are not
opened or fetched. The subject is previewed but not sent to inference as
a separate field. Unlike Graph's unique-body feature, an EML may include
quoted earlier correspondence in its plain-text body; review the original
email before selecting it. HTML-only messages, unsupported MIME structures,
malformed or missing sender/date metadata and over-limit bodies are rejected.
Message headers are not authenticated by this import; do not treat them as
verified customer identity or evidence of receipt time.

The same mailbox alias and sender scope both the order identity and a stable
message ID. If the file contains a supported Message-ID, it is used for
deduplication; otherwise only identical file bytes deduplicate. Changing the
alias can create duplicate orders; a reused Message-ID may be treated as a
duplicate. Outlook Graph imports use a separate namespace, so avoid importing
the same email through both routes. If interrupted after confirmation, retry
the same selection with the same alias. This is a manual import, not a mailbox
sync, monitor or Gmail API integration. No mail is sent or changed.

## Why this path precedes direct Gmail API integration

Google classifies Gmail message-body access (including read-only access) as
a restricted OAuth scope. Verification and, where restricted data is stored
or transmitted via servers, security-assessment requirements may apply. Its
[Workspace developer policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)
also limits data use and transfers. See the [scope documentation](https://developers.google.com/workspace/gmail/api/auth/scopes).
Using direct API access or a cloud model with API-derived data would require
a separate policy and verification review. Manual import of files deliberately
downloaded by their authorized user avoids the need for the application to
request those Gmail API scopes; it does not waive privacy, copyright, provider,
or workplace obligations applicable to the data or its use.

Start with fictional messages. The imported body is stored in the connected
database and may subsequently be processed by the configured model; switching
to cloud later may expose queued content to an external provider and incur
user-account charges. The adapter does not copy the selected source files into
the app's state directory, and it cannot remove the user's original downloads
or synchronize remote deletions. DPAPI does not encrypt the original files
or business data. Read the [privacy checklist](PRIVACY.md) before real use.
The current tests use synthetic files and the existing signed local ingress;
Windows graphical acceptance and Store packaging are still pending.
