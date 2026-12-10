# Optional Copilot Studio gateway (experimental)

This is the pipeline-side adapter for a tenant-owned service, not a
Microsoft endpoint or a bundled Copilot Studio SDK. An experimental
separate tenant backend is now provided in `integrations/copilot_gateway.py`.
No change to the default OpenAI, local inference, speech, JSON or WhatsApp
contracts. The backend must be approved and qualified before live use.

## Configuration and rollback

Select one fixed extraction-only agent through the gateway. Do not select
this provider before your tenant administrator has provisioned and
qualified the service. In private `.env`:

```dotenv
AI_PROVIDER=copilot_studio_gateway
AI_BASE_URL=https://gateway.example.invalid/v1
AI_MODEL=copilot-studio
AI_API_KEY=
AUTO_ACCEPT=0
OPENAI_FALLBACK_MODEL=
AI_DAILY_CALL_LIMIT=20
AI_MONTHLY_CALL_LIMIT=100
AI_DAILY_TOKEN_LIMIT=0
AI_MONTHLY_TOKEN_LIMIT=0
AI_TIMEOUT_SECONDS=120
```

Replace the example hostname and set an independent random gateway bearer
secret of at least 32 URL-safe ASCII characters. The limits are examples,
not a pricing recommendation. Never put an Entra credential, interactive
user token, or real gateway secret in Git, an installer or TOML. The
existing [non-secret TOML fields](CONFIGURATION.md) override matching
dotenv values; check them before restart. The worker does not use
environment proxies for this provider. Configure trusted TLS and
administrator-controlled DNS. No redirect is followed. Do not install a
trust-all TLS verifier.

For rollback restore the previously validated provider, model, base URL,
secret, budgets and fallback/auto-accept settings, restart the application
and reprocess affected reviews deliberately. No database migration or
model download is introduced.

## Version 1 gateway contract

The pipeline sends one authenticated HTTPS POST to `/v1/extract` with
`Authorization: Bearer <independent-gateway-secret>` and JSON content
(instructions, data, name, and the task's JSON schema). It requests
identity encoding. The request has a 1 MiB UTF-8 limit and is already
pseudonymized by the existing pipeline, including instructions and
data strings. The gateway does not receive raw audio, the reversible
mapping, source credentials, or database access. Pseudonymization is
not anonymization. Schema and task metadata must not contain personal data.

The gateway returns a 2xx application/json response with no compression
and exactly these top-level fields:

```json
{
  "status": "completed",
  "output": {},
  "usage": null
}
```

Here the empty output is illustrative only; actual output must be a
single object conforming to the supplied task schema. No markdown fences,
multiple replies, tool calls, attachments or user-input requests are
accepted as results. Usage is either null (unknown) or an object with
both nonnegative integer `input_tokens` and `output_tokens` counters
provided by a reliable upstream source. The pipeline does not equate
unknown usage with zero billing: existing storage records missing
token counts as zero, so token limits are disabled for this provider.
Both daily and monthly call limits must be positive; each attempt is
reserved before invocation. Gateway/tenant quotas and consumption
monitoring are additionally required. Copilot credits are not tokens.
The response is limited to 256 KiB; HTTP phase timeouts and elapsed-time
checks bound reads, but are not a hard kill of a remote operation.
The gateway must independently enforce a total deadline.

A non-2xx response, incomplete status, malformed envelope, unsupported
encoding, oversized body or schema error fails through the existing
retry/review path. There is no model fallback. A successful response is
validated again locally, and every result, including non-orders,
requires operator review. No automatic order application or ignore.

## Separate tenant backend

The experimental reference backend targets the published public-cloud
agent connection URL and certificate-based Entra authentication only.
It uses the official Python SDK 1.10.0 and Azure Identity 1.27.1 in an
independent virtual environment, not the desktop installation. On a
trusted backend host, from a reviewed checkout:

```sh
python -m venv .gateway
.gateway/bin/python -m pip install -r requirements-copilot-gateway.txt
.gateway/bin/python -m pip check
.gateway/bin/python -m uvicorn integrations.copilot_gateway:create_app --factory --host 127.0.0.1 --port 8081 --workers 1 --no-access-log
```

Set `COPILOT_TENANT_ID`, `COPILOT_CLIENT_ID`,
`COPILOT_CONNECTION_URL` (copy the published App-channel connection
string), `COPILOT_CERTIFICATE_PATH` (protected PEM certificate with
private key), and `COPILOT_GATEWAY_SECRET` in the backend's protected
environment. The gateway secret is the corresponding pipeline AI_API_KEY,
not the Entra certificate or token. Use an authenticated HTTPS reverse
proxy with request/time/rate limits, no request body logging and no
public access to the loopback listener. Protect the certificate with
service-only filesystem permissions. No actual certificate is bundled.
The backend accepts only the stock `order_extraction` schema, rejects
concurrent requests, creates a new SDK client and conversation per call,
and rejects interactive/attachment/multiple message responses. A single
message must be followed by the protocol `turn.complete` activity; a clean
stream EOF alone is not treated as completion. This fail-closed requirement
is tested with synthetic SSE through the pinned SDK parser; live agent
compatibility still requires tenant qualification. SDK trace
hooks refuse redirects and restrict request destinations to the configured
public-cloud host; the SDK itself handles the D2E protocol. The
certificate identity requests the public Power Platform application scope.
The backend returns unknown token usage. The SDK's internal SSE parser
and line limits are not a full total-wire-byte quota; configure tenant
and network resource limits separately. No live tenant test has run.

## Tenant implementation and acceptance gates

Use the [Microsoft 365 Agents SDK](https://learn.microsoft.com/microsoft-copilot-studio/agents-experience/integrate-copilot-studio-web-native-apps)
in a trusted backend, not the desktop installer. Microsoft documents
application access for Microsoft Copilot Harness agents, with the
Power Platform application permission `CopilotStudio.Copilots.Invoke`,
agent sharing, published app-channel connection settings and applicable
billing. Standard harness supports delegated access only. The tenant
administrator must approve the S2S onboarding and protect any separate
anonymous channels; do not lower organizational access policies.

The service must authenticate its own callers before forwarding anything,
restrict the configured agent and credential destination, create a fresh
conversation for every request, enforce size and elapsed deadlines,
reject redirects or unexpected activity types, validate one JSON object,
avoid automatic retry after uncertain remote completion, and never log
credentials, request bodies, transcripts or responses. Use the existing
pseudonymized request only. Configure the agent for extraction, without
tools/actions, external grounding or write access. Keep the upstream
credential on the backend, ideally certificate or workload identity.
No Entra secret should be distributed in the pipeline installer.

Live qualification still requires an authorized tenant, approved agent
configuration, SDK version and dependency review, negative authorization
tests, independent request isolation and privacy/retention approval,
representative extraction accuracy, and real quota/billing checks. The
pipeline-side tests use synthetic requests and mocked HTTP; they do not
prove that a live Copilot Studio agent or a tenant gateway is available.
