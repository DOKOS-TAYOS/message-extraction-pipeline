# Runtime configuration

Existing dotenv-only installations still work. You do not need to rebuild the application to change a source, model or output. Keep `.env` for secrets and deployment settings, `pipeline.toml` for optional non-secret pipeline choices, and `instructions.txt` for optional business-specific instructions. The pipeline does not require all three files. For a native installation, copy
[the TOML example](../config/pipeline.example.toml) to `pipeline.toml` in the
application's working directory. For the Windows installer, put it alongside
`.env` in `%ProgramData%\MessageExtractionPipeline` after setup. See
[Windows setup and restart instructions](WINDOWS_LOCAL.md). Keep passwords, tokens and API keys in the
private `.env` file. Do not copy real configuration into Git or an installer.

At startup, process environment values take precedence over dotenv values as
before. If TOML exists, its explicitly specified **non-secret** fields take
precedence over the matching legacy settings. Unspecified fields keep their
legacy values. `MEP_ENV_FILE` and `MEP_PIPELINE_FILE` select alternative files;
an explicitly named missing file is an error. Paths in the configuration are
relative to the application's working directory unless absolute. Unknown TOML
fields and invalid types fail startup instead of being silently ignored.
Restart the application after changes. There is no live module loading. If using the full TOML example, fill in the input tables and model before starting; empty values in the example override existing matching `.env` settings. For Docker, use the existing `.env` settings unless you explicitly mount the TOML and instruction files into the container and configure their paths.

## Active module

The static installation selector is `MEP_MODULE=orders` in the environment or
`module = "orders"` under `[task]` in TOML (same precedence rules as above).
Omission preserves the existing orders deployment, including `orders.sqlite3`
and XLSX/JSON exports. Only orders is available in the normal service; other names are rejected
before loading business files or creating the database. Explicit offline
time_tracking and work_reports pilot checks are described in
[Module acceptance](MODULE_ACCEPTANCE.md). This is not a plugin
path or an inference-based router. Do not repurpose the data directory for a
different module. The orders database now carries the module-specific SQLite
application ID (0x4D45504F). Known unmarked orders schemas are migrated and
marked transactionally; incompatible IDs or schemas are rejected before DDL
or journal-mode changes. The identifier is a compatibility guard, not a
cryptographic signature. Use only trusted app-owned database files, back up
the data directory before upgrades, and never manually change the ID.

## Inputs and outputs

Use native WhatsApp sources (one or several numbers under one Meta app) or
authenticated JSON ingress, including both at once. For example:

```toml
[inputs]
whatsapp_phone_id = "123456789"
whatsapp = { second_shop = "987654321" }
json = { sales_email = "SALES_EMAIL_SECRET", other = "OTHER_SECRET" }

[output]
format = "xlsx"
```

Set independent HMAC secrets in `.env`; the values in the JSON source table
are **names of environment variables**, not secrets. To disable a previously
configured input, explicitly clear its corresponding TOML value. Keep source
names and the legacy phone ID stable to preserve historical order identities.

Use external adapters for Gmail, Outlook, other messaging systems and ERPs.
Their input contract and signature verification are described in
[EXTENDING.md](EXTENDING.md). For export, choose `xlsx` or `json`. A trusted
local adapter can also retrieve reviewed order JSON via the authenticated
[operator API](SITES.md), even when Excel is the selected download format.
This is not a delivery queue; reconcile stable order IDs and versions before
sending anything to an ERP. Do not infer completion of external delivery from
a successful download.

## Optional voice notes

Audio remains disabled by default. See [audio setup](AUDIO.md) for
`WHATSAPP_AUDIO_SOURCES`, `AUDIO_ENGINE`, model/runtime paths and the separate
Meta media credential. Local engines are `parakeet`, `whisper` and
experimental Spanish-only `cohere`. The
optional `gemini` and `azure_speech` engines require `AUDIO_ALLOW_CLOUD=1`,
independent API credentials, explicit model/resource and positive daily/monthly
call limits. Optional contrast is disabled unless `AUDIO_SECONDARY_ENGINE` is set.
The original text and JSON contracts are unchanged. Keep all audio settings
in the private dotenv configuration.

## AI provider

Choose one provider and an enabled model ID. The fallback, if selected, uses
the same provider; it is disabled by default.

| Provider | API and credentials |
| --- | --- |
| `openai` | Responses API; `OPENAI_API_KEY`; approved standard/EU endpoint |
| `chat_completions` | Explicit compatible HTTPS endpoint with strict JSON Schema; `AI_API_KEY` |
| `azure_openai` | Azure OpenAI/Foundry v1 strict JSON Schema deployment; `AI_API_KEY` |
| `anthropic` | Fixed Anthropic Messages API; `AI_API_KEY`; model with structured outputs |
| `llama_cpp` | Local llama-server chat API with schema constraints; optional `AI_API_KEY` |
| `copilot_studio_gateway` | Experimental tenant-owned HTTPS extraction gateway; independent `AI_API_KEY`; mandatory review |

### Budget-limited text recovery

The worker checks the shared UTC daily/monthly call and token limits before
each actual provider call. If an already deferred text job reaches its retry
deadline while the local budget is still exhausted, the worker postpones the
next check (up to 60 seconds) without claiming the job again or incrementing
its attempt/failure counters. The displayed pause retains the last actual
failure and its timestamp; the next retry time may be a budget check, not a
provider request. When the budget opens again, the normal atomic reservation
is still required before sending any request.

This check applies only to queued, previously deferred text jobs with an
existing inference pause, a configured limit, and a batch that would require
inference. Demo/manual review and pending audio transcription retain their
existing behavior. Recovery does not change profile consent, provider
selection, token accounting or authentication.

### Optional persistent local/cloud profiles

This is an opt-in alternative to editing the AI fields every time. Copy
[the profile example](../config/ai-profiles.example.json) to a private, writable
configuration directory, then set `MEP_AI_PROFILES_FILE` in your private
`.env` to its absolute path. Provide the API credentials in the
corresponding `MEP_PROFILE_KEY_...` environment variables (one per provider
or account). Never put keys in the JSON file. The reference `key_env` is
optional only for a local profile. Keep the directory protected by OS
permissions; do not include personal configurations in installers or Git.

On startup the selected profile overrides the provider, model, base URLs,
fallback model, timeout and inference API credentials from TOML/environment.
No profile inherits another profile's credentials or endpoint. All existing
source, audio, authentication, rate limit, usage budget, and task settings
continue to apply globally, including existing provider validation.

In the authenticated operator panel, open **Configuración de IA** and select
the desired preconfigured profile. Remote selection requires explicit
confirmation because messages may be sent to a provider and API fees may
apply. Saving does not make an API call, restart the service, or change the
running worker. Restart using the existing service controls, including when
editing the selected profile's settings on disk. Pending jobs may use the
new profile after restart. A local text inference profile does **not** disable
external sources or separately configured remote audio. Demo mode still
skips inference. No automatic local-to-cloud failover is introduced.

Edit the JSON with the service stopped and configure credentials in the
environment before startup. The panel only selects existing profiles; it
does not edit endpoints or secrets. Operate a single service instance per
configuration file. A missing or invalid explicitly configured file fails
startup; an invalid pending selection is rejected without changing the saved
file. This validates configuration rather than probing API connectivity.

Without `MEP_AI_PROFILES_FILE`, the existing settings behavior is unchanged.

Anthropic example:

```toml
[ai]
provider = "anthropic"
model = "YOUR_ENABLED_CLAUDE_MODEL"
base_url = ""
fallback_model = ""
```

Put the Anthropic key in `.env` as `AI_API_KEY`. No provider SDK is needed.
The adapter uses the [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
contract; custom response schemas must be supported by that API. The same
local schema and business validation still apply.

For local inference, download and verify an appropriate official
[llama.cpp release](https://github.com/ggml-org/llama.cpp/releases) and obtain a
GGUF instruction model with an appropriate license and supported chat template.
Run it separately; do not bind llama-server to a public interface:

```powershell
.\llama-server.exe --model C:\models\model.gguf --alias local-orders --host 127.0.0.1 --port 8080
```

Keep the window open while serving, or press Ctrl+C to stop the server. Check
`http://127.0.0.1:8080/health` before sending work to this provider.

```toml
[ai]
provider = "llama_cpp"
model = "local-orders"
base_url = "http://127.0.0.1:8080/v1"
fallback_model = ""
timeout_seconds = 120
```

Only explicit loopback HTTP URLs are accepted for this provider. Production
worker and evaluation clients do not use environment proxies for it.
The optional key must match the server if server authentication is enabled.
Do not enable server request/prompt logging with customer data. No model or
runtime is downloaded automatically. The server must already be running
and its lifecycle is separate from the pipeline. Choose context size, hardware
backend and model based on the actual laptop; CPU performance is not guaranteed.
See the [llama-server protocol](https://github.com/ggml-org/llama.cpp/tree/master/tools/server).
This local profile targets a native installation, not host loopback through
a Docker container.

`timeout_seconds` is optional (5–600 seconds, default 35). For slow local
models, benchmark and increase it if needed. The default container stop grace
period is sized for the default timeout; adjust the deployment grace period
if deliberately increasing the timeout there.

## Task and business instructions

```toml
[task]
instructions_file = "instructions.txt"
```

The optional UTF-8 file (1–16000 characters) is loaded once at startup and
appended to the existing order instructions, inside the existing local privacy
boundary. It is trusted administrator-authored content, not customer input.
It must not contradict the base safety rules or include customer data or secrets.
The audit and evaluation record a SHA-256-derived instruction version when
custom instructions are used. Re-run the evaluation when changing them, and
keep automatic acceptance disabled until the quality gate is met.

For code-level changes, use the existing typed task and validator injection
points in `create_app` and the domain-independent `run_pipeline`; see
[EXTENDING.md](EXTENDING.md). No dynamic imports or arbitrary executable
paths are accepted from TOML. An unrelated application needs its own schema,
persistence and review semantics; the deployer does not need to know those
business rules.

### Evaluated order profile

The completed [text-order evaluation](EVALUATION.md#7-completed-text-order-evaluation-2026-12-13)
uses the trusted operation contract in
[action-clarification-v1.txt](../benchmarks/orders/action-clarification-v1.txt)
in addition to the base prompt. Copy that UTF-8 file unchanged into the
deployment working directory as `instructions.txt` (including native
installer deployments). This is an explicit opt-in profile, not a change
to the base prompt or to existing installations. Do not use the rejected
action-ambiguity-v1.txt candidate.

With dotenv configuration, set these shared values, and ensure any
active pipeline.toml does not override them:

```dotenv
TASK_INSTRUCTIONS_FILE=instructions.txt
AUTO_ACCEPT=0
DEMO_MODE=0
OPENAI_FALLBACK_MODEL=
AI_TIMEOUT_SECONDS=120
```

Select exactly one provider. For the tested Cloud profile:

```dotenv
AI_PROVIDER=openai
AI_MODEL=gpt-6-luna
OPENAI_BASE_URL=https://api.openai.com/v1
AI_BASE_URL=
```

Set the API key securely in the existing private configuration only,
with approved billing and data-processing settings. For the tested
local profile:

```dotenv
AI_PROVIDER=llama_cpp
AI_MODEL=qwen3.5-4b
AI_BASE_URL=http://127.0.0.1:8080/v1
```

The measured local runtime was the frozen Windows/WSL llama.cpp build
c3e91d61 with Qwen3.5-4B-Q4_K_M.gguf, context 16384, GPU layers 99,
threads 4, temperature 0, reasoning budget 0, single slot, Jinja chat
template and no multimodal projector or web UI. The
[benchmark launcher](../benchmarks/orders/run_local.py) records the exact
flags and model hash. Do not run that historical launcher on real
messages; operate a separately managed loopback server without prompt
logging. Both profiles used the 2000-token output cap, no fallback,
the same synthetic 44-product catalog and the shared deterministic
validator. Confirm actual provider/model availability and catalog
compatibility during deployment. These settings are documented from
the measured evaluation; this guide does not establish that the native
installer or a business installation has been retested with them.

## Verification

The test suite includes mocked cloud providers and the native Windows workflow exercises a real llama-server with a small synthetic fixture. Real model/account compatibility
and latency still need a synthetic live test and an approved business
evaluation before deployment. Keep `AUTO_ACCEPT=0` initially.

### Microsoft Foundry structured extraction

The additional `azure_openai` provider uses the Azure OpenAI/Foundry v1
Chat Completions endpoint and an independent API key. Configure a
customer-owned resource, a deployment supporting strict JSON Schema and
the usual pseudonymized extraction pipeline:

~~~dotenv
AI_PROVIDER=azure_openai
AI_BASE_URL=https://your-resource.openai.azure.com/openai/v1
AI_MODEL=your-deployment-name
AI_API_KEY=
~~~

The supported public Azure hosts are resource.openai.azure.com and
resource.services.ai.azure.com, with the exact /openai/v1 path. The
adapter uses the api-key header; other existing providers retain their
authentication. The deployment name is not necessarily the public model
name. See [Microsoft structured outputs](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/structured-outputs).
No Microsoft 365 Copilot license or Graph access is required, and no
Microsoft integration is activated unless selected. Use separately
authorized Azure billing, data-processing and network settings. Entra
ID authentication and live Azure acceptance remain pending.

Optional speech contrast and Azure Speech settings are documented in
[AUDIO.md](AUDIO.md); they are independent of this extraction provider.

### Microsoft Copilot Studio direct invocation design

Microsoft documents a separate service-to-service (S2S) path through the
[Microsoft 365 Agents SDK](https://learn.microsoft.com/microsoft-copilot-studio/agents-experience/integrate-copilot-studio-web-native-apps)
(updated 2026-11-26). A published agent using the Microsoft Copilot Harness
can be invoked with a same-tenant application identity, the Power Platform
application permission `CopilotStudio.Copilots.Invoke`, explicit agent
sharing and suitable billing. Standard-harness agents support only
delegated access. The Microsoft 365 Copilot Chat beta API also requires
delegated access and broader Graph scopes; do not use it as an unattended
production extraction engine.

The optional gateway provider now implements the pipeline side of that
integration; see [the gateway contract](COPILOT_GATEWAY.md). An
experimental separate certificate-authenticated backend is provided,
using the official SDK; it still requires live tenant qualification.
A direct SDK provider is not included in the core application. Do not copy interactive
user tokens, automate a web session, or expose a client secret in a
desktop/browser distribution. Follow the published agent connection URL,
not a guessed endpoint; verify resource access, negative authorization,
redirects, timeout, response size and request isolation. The current S2S
onboarding guide requires a published agent configured with No
authentication for the end-user channel; the SDK caller is still
authenticated. The tenant administrator must restrict independent anonymous
channels, verify agent sharing and data policies, and not weaken
organizational controls to accommodate the adapter.

Use a dedicated extraction-only agent with no external tools, write
actions, business-data grounding or side effects. Send only the existing
pseudonymized request, isolate each batch in its own conversation, require
one parseable schema-conforming JSON result, validate again locally,
reserve usage before invocation and require human review. Do not claim
the agent itself enforces JSON Schema or that a Copilot seat includes
unattended consumption. Live tenant identity, SDK behavior, costs, and
privacy validation are release gates. The gateway client is experimental and tested with mocks, not a live
Copilot Studio agent. Azure OpenAI and Azure Speech are separate
selectable adapters.

A Copilot Studio agent can also be published into Microsoft 365 Copilot
and Teams, independently of the extraction service. A customer-authorized
connector may later expose narrowly scoped read-only operator status
through the existing [server-to-server API](SITES.md), initially with
order access disabled. Do not expose its full order/review bearer token
to a broadly shared agent, browser, or prompt. No new public endpoint
or Microsoft connector is required by the existing product.
