# WhatsApp Business Platform in the Windows desktop preview

This optional receiver reuses the official Meta Cloud API webhook
already implemented by the pipeline. You own the Meta app, business account,
test phone number and public HTTPS endpoint. There are no maintainer credentials,
servers, subscriptions or relay services. This feature does not use WhatsApp
Web automation, personal-account credentials, unofficial libraries, polling,
chat history or message sending. Text is the default; optional authorized voice
notes use the separate [audio configuration](DESKTOP_OPTIONS.md).

**Synthetic test-number pilot only.** Follow [WhatsApp setup](WHATSAPP.md)
for creating your own Meta app and test assets. Do not migrate an existing
business number or expose real conversations without the applicable approvals
and a production security and privacy assessment.

## 1. Configure the local receiver

Prepare the connected data workbooks and a local inference runtime as in
the [desktop guide](DESKTOP.md). Start the source-checkout preview from the
repository root on Windows:

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop
```

1. Open **WhatsApp Business**. Enter the test **Phone number ID**
   (not the displayed telephone number or WABA ID) and the Meta **App secret**.
   The launcher generates an independent random verification token.
2. Select **Guardar y activar** and confirm the synthetic pilot. The launcher
   stores the credentials with current-user DPAPI; it never needs Meta's
   access token for receiving text. Reopen the dialog to copy the verification
   token when configuring Meta. Changing the phone ID requires re-entering the
   secret; changing an ID or secret generates a new verification token.
3. Save **Conectado** mode and the approved AI profile, then **Iniciar** or
   **Reiniciar**. The window should display the active local webhook
   `http://127.0.0.1:8766/webhook`. The main operator panel remains at
   `http://127.0.0.1:8765`. Demo mode never opens the webhook port.

Saved edits, disabling and forgetting credentials take effect at service
restart, not during the currently running session. To stop receiving now,
stop the service and close your external tunnel. A bind error on either port
prevents partial startup.

## 2. Supply your own HTTPS endpoint

Meta needs a [public HTTPS endpoint with a valid certificate](https://developers.facebook.com/docs/graph-api/webhooks/).
Use a tunnel account owned by you or your business. A named tunnel with your
own stable hostname avoids changing the Meta callback on every run. For example,
follow the [Cloudflare Tunnel guide](https://developers.cloudflare.com/tunnel/get-started/)
to install its separately distributed connector and set up a published
application route. The origin **must** be `http://127.0.0.1:8766`.
Cloudflare (or another provider supporting this HTTP delivery) is optional,
independent and not operated by this project. Check its current terms,
costs, eligibility, domain requirements and privacy arrangements.

For a short fictional-data test only, the repository's existing Quick Tunnel
approach can target this isolated port instead of the full application. After
installing cloudflared from its official source, in a separate PowerShell
window and only while the connected receiver is active:

```powershell
cloudflared tunnel --url http://127.0.0.1:8766
```

Keep it running. The output shows a temporary HTTPS origin. It changes when
the Quick Tunnel restarts; it is not a production or guaranteed delivery
service. For a stable hostname, use the named tunnel setup above instead.
Do not pass provider credentials to this application, share the tunnel token,
or point any tunnel at the panel's port 8765. The app does not download,
start, update, contract or authenticate a tunnel for you.

Before subscribing Meta, request your actual published origin's root and
`/health` (replace the example hostname). Both must return 404 from the
isolated receiver; do not proceed if the panel appears.

```powershell
curl.exe -i https://your-test-host.example.com/
curl.exe -i https://your-test-host.example.com/health
```

The desktop listener uses the actual local TCP port, not the Host or forwarded
headers, to allow only exact GET/POST `/webhook` traffic on port 8766. The
panel, operator API, assets, health routes and signed JSON ingress are not
available on that listener, even with valid local credentials. The existing
webhook validates the verification token and HMAC signature on the exact POST
body, rejects oversized requests and accepts only new text events addressed to
the configured phone ID by default; optional authorized voice notes can be
enabled separately. The tunnel must preserve the raw body and signature.
No public rate limiter, DDoS guarantee or production TLS/mTLS configuration is
provided by the launcher.

## 3. Subscribe test delivery and verify

1. In your own Meta dashboard, set the callback URL to the public HTTPS
   origin + `/webhook`, with the verification token from the launcher.
2. Verify and save, subscribe to `messages`, and ensure the app is subscribed
   to the intended WABA as in [the main setup guide](WHATSAPP.md#4-configure-and-subscribe-the-webhook).
   Existing accounts and live mode may require permissions, app review,
   business verification or approved onboarding. Do not evade those gates.
3. Send fictional text from a verified test recipient, then open the local
   panel and review the proposal. Repeat delivery of an event ID is
   deduplicated. Each configured phone number has its own source namespace;
   switching numbers does not merge unrelated sender histories.
4. Stop the app and tunnel when finished. To disable in future sessions, select
   **Desactivar** and restart; **Olvidar** removes local credentials upon
   saving but the previous service snapshot can still receive until stopped.
   Unsubscribe the app in Meta and revoke unused credentials separately.
   Imported data remains in your connected database.

The computer and external connection must remain available for automatic
delivery. The app is not a hosted message queue; it cannot guarantee recovery
after extended downtime. This pilot does not check your live Meta configuration,
network, tunnel, account approval or API provider.

## Terms, costs and data boundaries

Meta's current [Business Solution Terms](https://www.whatsapp.com/legal/business-solution-terms/)
(updated March 6, 2026 as checked in December 2026) restrict AI providers'
primary AI functionality, describe certain regional exceptions, and impose
conditions on using AI providers as third-party service providers, including
written agreements, limited processing purposes and restrictions on using
business data to train or improve AI systems. The pipeline is intended for
business order administration, not a general-purpose chatbot; this is not a
determination that the proposed deployment qualifies for any exception or
ancillary-functionality rule. Review the current terms and your actual business,
territory and model provider before processing real data.

A tunnel provider terminates public TLS and may process raw message content
and request metadata (including callback verification parameters); a cloud AI
provider may receive pseudonymized but potentially personal data. Obtain
appropriate processing arrangements, prevent prohibited training or other reuse,
check access/log retention/incident procedures, lawful basis and transparency,
and implement local deletion and retention policies. See [privacy](PRIVACY.md).
The free open-source app does not include third-party domain, tunnel, Meta or
model services; any costs and accounts belong to the user. Local inference does
not remove the external HTTPS delivery boundary.

The current implementation is tested with synthetic signed webhook envelopes
over real loopback sockets. No actual Meta account, external tunnel,
production data, paid inference, native Windows visual acceptance or Store
package is included in this verification.
