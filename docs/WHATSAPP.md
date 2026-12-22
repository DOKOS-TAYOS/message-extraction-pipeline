# WhatsApp Business Platform: setup from zero

This service receives **new inbound text messages** through the official Meta Cloud API. Optional [local Ogg/Opus voice transcription](AUDIO.md) is a separate development feature, disabled by default. It does not send WhatsApp messages, automate WhatsApp Web, read existing chat history, or download other attachments. Installing the software alone does not grant access to a WhatsApp account.

This guide describes the Meta setup as of 2026-11-27, using Meta's [platform documentation](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview), [webhook verification documentation](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/) and [official API collection](https://www.postman.com/meta/whatsapp-business-platform/collection/wlk6lh4/whatsapp-cloud-api). Menu names, eligible business accounts, Graph versions and permission requirements may change. The maintainer subsequently completed a synthetic test-number trial on 2026-11-28. Production onboarding remains unverified.

For the per-user Windows launcher, prefer the [desktop WhatsApp pilot](WHATSAPP_DESKTOP.md),
which isolates the public webhook from the operator panel and uses encrypted
local Meta configuration. The server and VPS instructions below remain separate.

## What you need before starting

- Access to the business’s Meta portfolio and permission to create an app.
- A test phone number or test assets provided by Meta. Keep the live number unchanged.
- A running service with public HTTPS (use a [local temporary test tunnel](LOCAL_WHATSAPP_DEMO.md) or the [VPS installation](INSTALLATION.md)).
- An AI provider key and synthetic catalog/template for the end-to-end test.

### Which credentials go where?

| Value | Where it comes from | Used by |
| --- | --- | --- |
| App ID | Meta app dashboard | Identifying the app in Meta |
| WABA ID | WhatsApp account in Meta | Subscribing the business account |
| Phone number ID | WhatsApp API setup | `META_PHONE_ID` |
| App secret | Meta app settings | `META_APP_SECRET`, verifies signed POSTs |
| Verify token | You generate it | `META_VERIFY_TOKEN`, verifies the callback |
| Meta access token | Meta | Optional account management calls; required separately for enabled audio retrieval |

Do not confuse the phone number with its ID, or the app secret with the verify token.

## 1. Decide how to connect the business number

Start with a test number. Do not delete, deregister, migrate or change the production phone number before establishing a safe cutover plan. There are two different products: the WhatsApp Business mobile app and the WhatsApp Business Platform (Cloud API). Having the mobile app does not by itself enable webhooks.

- **New number:** use a number eligible for Cloud API registration and verification.
- **Existing Business app number:** investigate Meta's officially supported coexistence onboarding. Meta describes simultaneous mobile app/API use on eligible numbers; it is not guaranteed for every account or direct app setup. If the client is not eligible, discuss an official partner/coexistence route or a separate number with the business. Do not assume standard registration preserves app access or history.
- **Existing Cloud API number:** confirm the business owns or has authorized access to its WhatsApp account, phone asset and subscribed app. Avoid disrupting an existing integration.

The business should own its Meta business assets and have an accountable administrator. Use named roles, two-factor authentication and authorized access rather than shared personal credentials. If providing a service to another business, assess Meta's Tech Provider/partner and app-review requirements rather than assuming access to your own test assets generalizes to customer assets.

## 2. Create the Meta developer application and test assets

1. Sign in at <https://developers.facebook.com/> and complete developer registration if prompted. Use **My Apps / Create App** and the WhatsApp/business messaging use case offered by the dashboard.
2. Create or select the business portfolio in <https://business.facebook.com/> and link the correct business assets. Add the WhatsApp product/use case to the app and open its API setup or getting started page.
3. Select the provided test business account/test phone number if available. Add and verify your personal test recipient as instructed by Meta. Record the **App ID**, **WhatsApp Business Account ID (WABA ID)**, and **Phone number ID**. These are different identifiers; the Phone number ID is not the displayed phone number with country code.
4. From the app's basic settings, reveal the **App secret** only in a private environment. Store it in the server's `.env` as `META_APP_SECRET`. Do not share it or put it into source code. An access token from the API setup page can be used to test Meta API management calls, but is not the app secret.
5. Complete any profile, privacy policy URL, business verification, permission/access review, two-step verification and other requirements shown for your use case. Test/development access may be limited to specific numbers or app roles. Verify the actual account state before enabling live delivery.

## 3. Prepare the receiving service

For the test-number trial on your own computer, follow [LOCAL_WHATSAPP_DEMO.md](LOCAL_WHATSAPP_DEMO.md). For a persistent VPS, follow [INSTALLATION.md](INSTALLATION.md) to configure DNS, Docker, Excel files and OpenAI. Keep `AUTO_ACCEPT=0`. Set these entries in the private server `.env`:

```dotenv
DOMAIN=orders.example.com
DEMO_MODE=0
AUTO_ACCEPT=0
META_APP_SECRET=<Meta app secret>
META_VERIFY_TOKEN=<independent random verification secret>
META_PHONE_ID=<test Phone number ID>
WHATSAPP_SOURCES={}
```

Replace placeholders; generate a verification secret with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Use a different random value for every independent secret. The verify token is chosen by you; it is neither the Meta access token nor the app secret.

Run `docker compose up -d --build` on the VPS. Confirm `https://orders.example.com/health` responds with `{"status":"ok"}` and that the operator dashboard requires authentication. DNS, a valid public TLS certificate, and ports 80/443 must work before configuring the webhook. Never expose Uvicorn's port 8000 publicly.

## 4. Configure and subscribe the webhook

1. In the Meta application dashboard, open WhatsApp configuration/webhooks. Configure the callback URL `https://orders.example.com/webhook` and the exact `META_VERIFY_TOKEN`. Use the WhatsApp Business Account object. Choose Verify and Save.
2. The dashboard sends a GET containing `hub.mode`, `hub.verify_token`, and `hub.challenge`. The application validates the token and returns the challenge as plain text. A successful challenge means the URL is reachable; it does not prove the subscription or model works.
3. Subscribe to the `messages` field. Ensure the app is subscribed to the correct WABA, not just the webhook field at app level. Use the dashboard's account subscription/onboarding flow. Where the selected Graph version and account type support it, Meta's official collection documents `POST /{WABA-ID}/subscribed_apps` to subscribe and the [Graph reference](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/subscribed_apps) documents inspecting the subscribed apps. Use the dashboard-supported Graph version and authorized token. The newer reference and older collection differ on whether creation is supported at that edge; if the operation is unavailable, follow the current account onboarding/dashboard flow rather than repeatedly forcing the call.
4. If making management API calls, use the required authorized token and asset access, commonly `whatsapp_business_management` for account management and `whatsapp_business_messaging` where needed for messaging. Use the Meta Graph API Explorer or the official collection, never paste tokens in this repository, screenshots, logs or a URL query. For text-only receiving, the Python service does not need a Meta bearer token after the webhook is configured; it validates `X-Hub-Signature-256` using `META_APP_SECRET` on the exact raw POST body.

In the local trial, successful callback verification and the app-level messages subscription were initially insufficient: GET `/{WABA-ID}/subscribed_apps` showed only Meta's test application. Subscribing the maintainer's application via POST and verifying it with GET restored delivery. See the [local trial](LOCAL_WHATSAPP_DEMO.md) for the exact Explorer procedure.

A dashboard sample event may use a different Phone number ID; the service intentionally ignores unknown phone IDs. Use a real inbound test message to verify the complete path. The service returns HTTP 200 after SQLite has committed accepted messages, independently of the later model call. Invalid signatures are rejected; retries with the same message ID are deduplicated.

## 5. Test the full flow

Use the test recipient to exchange messages with the test number as permitted by Meta's test setup. Send synthetic messages from the recipient to the test number. Examples assume the demo catalog:

```text
Ponme 3 kg de tomate pera
Mejor 5 kg de tomate pera
Y 2 cajas de leche entera
```

Check the dashboard queue and **Revisiones** after the debounce interval (45 seconds by default, bounded by 180 seconds plus backlog and inference time). Verify the proposal, approve or correct it, then download the Excel/JSON snapshot. Test a greeting, a question, an ambiguous product, a cancellation, a repeated provider ID, and an API error. Keep the actual catalog and any production data out of the test setup. For API problems check `docker compose logs --tail=100 app`; the logs intentionally avoid original messages and provider response bodies.

## 6. Connect a real number safely

Use Meta's supported onboarding/registration flow for the selected account and number. The [platform overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview) links to Business app coexistence and partner onboarding. For an eligible newly registered Cloud API number, follow Meta's phone verification and two-step PIN flow; [register API reference](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account-to-number-current-status/register/) applies only when the onboarding flow requires it. Do not reuse a PIN or register a number already in use without checking the migration/coexistence requirements.

Confirm the number is connected, app has access to the business asset, webhook is subscribed, required business verification/app review/live mode is complete, and current provider terms and privacy conditions are approved. Some third-party business integrations require additional approval. Use a new or backed-up database for cutover; replacing `META_PHONE_ID` after collecting data can merge customer contexts across numbers because the original phone uses the legacy identity namespace. Prefer a new stable name in `WHATSAPP_SOURCES` for additional numbers under the same app. See [EXTENDING.md](EXTENDING.md).

Switch to the real Phone number ID only with the business's approval. Recreate the app container with `docker compose up -d --force-recreate app` to apply `.env` changes. Validate inbound messages from actual allowed recipients and, for coexistence, that the mobile app still behaves as expected. Keep manual approval during the pilot, review costs and quality, and retain the previous order-handling procedure as a fallback. The service does not respond to customers, confirm stock, or see the operator's outgoing messages; arrange manual clarification and avoid a workflow that depends on the AI seeing replies it does not ingest.

## 7. Troubleshooting

| Symptom | Check |
| --- | --- |
| Verification fails | Public HTTPS, path `/webhook`, exact verify token, `DEMO_MODE=0`, at least one configured phone ID. |
| Webhook receives 403 | App secret and signature; confirm the sender is Meta and proxy has not changed the body. Do not disable verification. |
| Verification succeeds but no real messages | `messages` field, subscription of the intended WABA, actual Phone number ID, app mode, test recipient, account/number status and permissions. |
| Webhook receives 400 | Payload schema, field types and timestamp; report malformed events without copying customer data to logs. |
| Webhook succeeds but no order | Text-only scope, unknown phone IDs, queue/debounce, existing review for sender, API errors, or a non-order. |
| AI fails | OpenAI project billing, API key, model access, provider schema support, regional setup, timeout and usage. Review manually. |
| Export fails | All pending jobs must be resolved; check template mapping, blank input region, date filter and capacity. |

## 8. Offboarding, changes and cost

Document who owns the app, WABA and number, the configuration, approved data processing and emergency contacts. Rotate app and bridge secrets in coordination with Meta/connector configuration; revoke unused management tokens. On withdrawal of access, unsubscribe the app through the authorized Meta flow and stop the service after safely reconciling pending orders and retention requirements. Deleting or moving the phone number is not a routine service update. See [PRIVACY.md](PRIVACY.md) for legal/operational checks. Consult current Meta pricing and terms for your account, particularly if sending responses or using a paid intermediary in the future. No sending endpoint or Meta messaging-cost optimization is implemented in this repository.
