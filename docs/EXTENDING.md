# Extension points and multiple sources

The application remains a single process and SQLite database, with no new dependencies. The current product is an order-management application, not a general workflow engine. The inference pipeline is reusable independently of orders, while order persistence, lifecycle and the review UI deliberately remain specific to that domain.

The optional [runtime TOML configuration](CONFIGURATION.md) selects the existing
adapters at startup without a rebuild. The Windows deployment uses the same
configuration and does not contain any order-specific business logic.

## Choose the change you want to make

- Change a model, add numbers under the same Meta app, enable a JSON bridge or switch between Excel and JSON: edit `pipeline.toml` or the corresponding legacy `.env` settings, then restart.
- Connect a different messaging service or downstream system: prefer an external adapter using the existing authenticated JSON contracts.
- Add an unsupported AI protocol: implement a small provider adapter.
- Add business-specific instructions: configure an optional instructions file. Change the typed task and validator only when the existing schema or deterministic rules are insufficient.
- Change the application’s purpose entirely: reuse the generic inference pipeline, but implement the new domain storage and UI.

Do not introduce a second worker, a dynamic plugin system or a new service just to add an adapter.

The [modular development roadmap](MODULAR_DEVELOPMENT.md) describes the planned
single-module-per-instance evolution; the [development checkpoint](DEVELOPMENT_CHECKPOINT.md)
records the implementation status and verification gates. The current runtime
still serves orders only; the static selector rejects unsupported modules.

## Module map

| Responsibility | Module | Contract |
| --- | --- | --- |
| Normalize incoming events | `app/sources.py` | `Source.messages(payload)` produces `(id, customer, text, timestamp)` inbox tuples. Authenticate at the HTTP boundary before calling it. |
| Durable queue, order lifecycle and audit | `app/store.py` | Same transactional store as the original product. |
| Privacy | `app/privacy.py`, `app/pipeline.py` | Create a new mapping per inference; mask instructions and JSON string values before any provider call; reject recognizable numeric identifiers. |
| Model task | `app/order_task.py` | Prompt, response schema, task context and selective evidence restoration. |
| Model provider | `app/providers.py` | `Provider.generate(model, request)` returns a validated model and normalized usage counters. |
| Deterministic processing | `app/domain.py` | Resolve catalog items and validate/apply proposed changes. |
| Output | `app/outputs.py` | `Output.render(rows)` returns bytes, with `filename` and `media_type`. |
| Composition | `app/main.py`, `app/worker.py` | One place to select the adapters and orchestrate processing. |
| Shared preparation | `app/task_context.py` | Format timestamps and compose/version trusted task instructions. |
| Shared worker lifecycle | `app/worker_runtime.py` | Poll, recover, purge retained text and report lifecycle telemetry; call domain processing explicitly. |
| Inbox and claims | `app/inbox.py` | Select and claim batches in the caller's transaction; explicit callbacks own domain context. |
| Order context | `app/order_context.py` | Capture order snapshots and evaluate dependent review gates within the caller's transaction. |
| Orders composition | `app/order_module.py` | Load validated order catalog/output, open the identified database and expose the existing worker entry point. |
| Database identity | `app/db_identity.py` | Check application ID and compatible legacy schema before migration; initialize within one transaction. |
| Static module contract | `app/module_spec.py` | Select the implemented module, its database filename and output formats before startup. |
| Order processing policy | `app/order_processing.py` | Evaluate fallback improvements and preserve ambiguous review scopes. |
| Order persistence | `app/order_store.py` | Apply, review, close, reprocess, audit and export orders; the caller owns the transaction. |
| Inference accounting and recovery | `app/inference_store.py` | Reserve budgets, record usage and manage durable pauses inside the caller's transaction. |

No dynamic imports from configuration, plugin discovery, external workflow engine, agent tools, or vendor-specific objects in the durable inbox. The output interface is a snapshot renderer, not an ERP write or dispatch API.

## One or several WhatsApp numbers

The original `META_PHONE_ID`, `META_APP_SECRET` and `META_VERIFY_TOKEN` configuration is unchanged. Additional numbers subscribed to the **same Meta app** use named entries in `.env`:

```dotenv
META_PHONE_ID=123456789
WHATSAPP_SOURCES={"shop2":"987654321","shop3":"555555555"}
```

All use `/webhook`. Unknown numbers are ignored. A legacy `META_PHONE_ID` retains its existing unscoped customer and message IDs; additional sources namespace IDs by stable source name. Keep names and phone assignments stable across restarts. A sender contacting two different sources has two separate order contexts by default, even if the external sender or message ID matches. Never silently merge identities across channels. If different Meta apps are required, add an app-specific authenticated route or a bridge using their own secrets; do not reuse another app's HMAC secret.

## Email or any other source

`JsonSource` is a generic authenticated ingress adapter. Configure a source name for each mailbox or connector, and a separate randomly generated HMAC secret in an environment variable (32+ characters). Do not use an OAuth access token as the signing secret.

```dotenv
JSON_SOURCES={"gmail_sales":"GMAIL_SALES_SECRET","microsoft_orders":"MS_ORDERS_SECRET"}
GMAIL_SALES_SECRET=
MS_ORDERS_SECRET=
```

A trusted connector/bridge receives the email using the official provider API, normalizes its sender, text and provider message ID, and POSTs to `/ingest/gmail_sales` or `/ingest/microsoft_orders`. Body:

```json
{"messages":[{"id":"provider-stable-id","sender":"customer@example.com","text":"Ponme 3 kg de tomate pera","timestamp":1795780800}]}
```

Signature header `X-Source-Signature` is `sha256=` plus the lowercase hexadecimal HMAC-SHA256 of the exact UTF-8 request body using that source's secret. Example for a trusted Python bridge (use HTTPS, read secrets from its environment):

```python
import hashlib
import hmac
import json
import os
import httpx

body = json.dumps({"messages": messages}, ensure_ascii=False).encode("utf-8")
secret = os.environ["GMAIL_SALES_SECRET"].encode()
signature = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
response = httpx.post("https://orders.example.com/ingest/gmail_sales", content=body,
                      headers={"Content-Type": "application/json", "X-Source-Signature": signature},
                      timeout=20)
response.raise_for_status()
```

The bridge should advance its provider cursor only after a successful response. Repeated messages with the same source and stable ID are deduplicated. Keep cursor/checkpoint and OAuth credentials local to the connector, use least-privilege read access, and distinguish the received body from quoted history or forwarded text. The current service does not fetch Gmail or Microsoft Graph mail itself; native OAuth, provider notification handling and cursor persistence are separate adapters still to implement and test. Multiple email bridges and WhatsApp numbers can be active together. Disable WhatsApp completely by leaving its phone IDs empty.

## Change model/provider

OpenAI Responses, compatible Chat Completions, Anthropic Messages and loopback llama-server are already implemented. The experimental [Copilot Studio gateway client](COPILOT_GATEWAY.md) uses the same protected inference boundary without adding an SDK to the application. Use [runtime configuration](CONFIGURATION.md#ai-provider) for the supported settings before writing a new adapter.

For OpenAI, `OPENAI_MODEL` (or overriding `AI_MODEL`) selects the model. `OPENAI_FALLBACK_MODEL` uses the same selected provider and is disabled by default. For a compatible HTTPS Chat Completions endpoint:

```dotenv
AI_PROVIDER=chat_completions
AI_BASE_URL=https://provider.example/v1
AI_API_KEY=
AI_MODEL=provider-model-id
OPENAI_FALLBACK_MODEL=
```

The second adapter requires `max_completion_tokens` and strict JSON Schema response support; do not assume all OpenAI-compatible endpoints implement them. This protocol was tested with a mock, not a live alternative provider. Verify privacy/retention terms, schema compatibility, latency, cost and model accuracy before use. For a different API implement `Provider.generate()` in a small module and pass its instance to `create_app(provider=...)`; its response is validated again by the pipeline. Send only the protected request instructions/data and the static schema/name to the chosen provider; never raw messages or mappings. The provider authorization secret goes only to the selected provider endpoint (HTTPS for cloud providers, explicit loopback HTTP for llama-server). Schema metadata and task names must not contain personal data. Providers must not log bodies or perform hidden tool calls.

## Change task, validation or objective

`build_request()` chooses the instructions, context and Pydantic response schema, and `app/domain.py` implements the order-specific deterministic rules. The order application accepts a replacement `task` and `validator` through `create_app(task=..., validator=...)`. For this application the task must still produce an `Extraction`, and the validator must return `(Order | None, list[str])`. This keeps the existing worker and review flow compatible. New order fields require corresponding schema, validation, UI and export changes. Keep custom task and validator functions typed, pure where possible, and test them with the same fixtures. Update `PROMPT_VERSION` after changing instructions; re-run the benchmark. The default validator checks explicit quantity/unit evidence, not full semantics; relative dates and written amounts go to manual review.

For an unrelated objective, reuse the generic `run_pipeline` directly with another `StructuredRequest` and a local processor, without importing any order domain code:

```python
from pydantic import BaseModel, ConfigDict
from app.pipeline import run_pipeline
from app.providers import StructuredRequest

class Contact(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    email: str

request = StructuredRequest(
    "Extract the email token exactly as provided. Never guess a missing value.",
    {"message": "Contact: compras@example.com"}, Contact, "contact_extraction"
)

# `provider` is an authenticated Provider; `model` is its configured model name.
def process_contact(result, masking):
    return masking.restore_identifier(result.email, "EMAIL")

email, usage = run_pipeline(provider, model, request, process_contact)
```

Use a nullable schema field if the task can have missing contact information; validate business semantics locally. The processor can return a typed result, a review decision or another value. Only the trusted local processor has access to the batch mapping. A wholly different application can reuse sources, privacy, providers and pipeline, but needs its own persistence, state transitions, review UI and output semantics. Do not pretend an order-specific database is a universal schema.

## Change output

`OUTPUT_FORMAT=xlsx` is the default; set `OUTPUT_FORMAT=json` to download structured order records without a template workbook. Both use the same transactional snapshot, date filter, review gate and authentication. JSON includes source, external customer ID, status, date and exact quantity strings. Excel keeps the original template mapping, with an optional `source` field. Use it when exporting multiple sources if the receiving business needs channel provenance. A custom renderer can be injected with `create_app(output=...)`.

For ERP integration, design a separate idempotent delivery adapter keyed by order ID and version, with delivery acknowledgements, retries and reconciliation. Do not turn an HTTP GET download into a side-effectful ERP submission.

## Compatibility and operations

The [native Windows installer](WINDOWS_LOCAL.md) deploys the same Python
entry points and contracts. Use `.env` and `pipeline.toml` for settings and
external JSON adapters for other systems. Package reviewed changes to typed
tasks or validators as a new runtime build.

Existing order databases and Excel mappings continue to work without schema migration. Back up before upgrading. A newly namespaced source must not replace the legacy phone configuration without an explicit migration of identities. Keep `AUTO_ACCEPT=0` until validating the new provider, sources and task with approved examples. Existing tests plus `tests/test_extensions.py` verify the privacy boundary, alternate schema/provider, multiple simultaneous sources, duplicate isolation, and output rendering with mock services. These extension tests use mocks. The separate Windows installer workflow tests real llama-server on loopback; a synthetic live WhatsApp/OpenAI trial was previously reported by the maintainer. See [verification](VERIFICATION.md) for the distinction between these checks and production acceptance.

## Speech provider boundary

Speech recognition is separate from the structured extraction interface.
`app/audio.py` retrieves authenticated Meta media, calls the isolated
`app/audio_worker.py` decoder and either recognizes locally or, with
explicit cloud opt-in, invokes the Gemini REST adapter. Its successful
transcript and usage counters enter the ordinary worker; the audio itself
is never part of a structured order request. Remote adapters must preserve
the same input/response/deadline limits, separate credentials, fixed
approved destinations, budget reservation, and mandatory review. Do not
reuse text-provider credentials or imply that raw audio is pseudonymized.
See [audio setup](AUDIO.md).

The optional contrast layer (`app/audio_agreement.py`, `app/audio.py`)
uses sequential primary/secondary recognition and an additive
`audio_contrasts` table. It retains the original primary for extraction
and the alternate for review only. The Microsoft Speech adapter implements
the same opt-in, deadline and usage reservation boundary. Azure OpenAI
reuses the existing strict-schema Chat Completions adapter with explicitly
validated Azure endpoints and API-key authentication; no Graph scopes
or new runtime dependency are introduced.
