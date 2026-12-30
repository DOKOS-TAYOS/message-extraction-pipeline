# Message Extraction Pipeline

Extract structured data from incoming messages with a modular, privacy-aware AI pipeline. Local pseudonymization and deterministic validation surround the model call. The included order workflow accepts WhatsApp messages or signed JSON and exports reviewed orders as Excel or JSON.

**Status:** functional pilot, not a production-certified release. The native Windows installer and its update/recovery/removal paths passed isolated Windows CI. The installer is unsigned and may be blocked by Windows application-control policies. A synthetic live WhatsApp/AI trial was reported successful. Before using real orders, complete the [deployment acceptance checklist](docs/INSTALLATION.md#before-switching-to-real-messages). Human approval is enabled by default.

**Start:** [Offline demo](#try-it-on-your-computer-free) · [Desktop preview](#try-the-windows-desktop-launcher-development-preview) · [Install](#download-and-install) · [Tests](#run-the-regression-tests) · [Deployment choices](#choose-a-connected-or-persistent-deployment) · [All guides](#which-guide-should-i-read).

## What it does

Suppose a customer sends these three messages:

> Ponme 3 kg de tomate pera.
> Y 2 cajas de leche entera.
> Mejor 5 kg de tomate pera.

The service groups the messages, asks the model to interpret them, checks the result against the product catalog and presents a proposed order for review. The operator can correct it before saving and exporting it.

| Product | Quantity | Unit |
| --- | ---: | --- |
| Tomate pera | 5 | kg |
| Leche entera | 2 | caja |

This is an illustrative result, not a measured model prediction.

The service also handles queries that are not orders, modifications, cancellations, duplicate deliveries and ambiguous messages. It does not send replies to customers or check stock.

## Try it on your computer (free)

Use this offline demonstration first. You need Git and Python 3.12 or 3.13,
but no Meta account, API key or GPU. Use a new checkout and synthetic inputs
only. Do not copy a production configuration or database into the checkout.

### Download and install

Windows PowerShell:

```powershell
git clone https://github.com/DOKOS-TAYOS/message-extraction-pipeline.git
cd message-extraction-pipeline
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt -c constraints.txt
.\.venv\Scripts\python.exe -m pip check
```

Linux/macOS (Python 3.12 installed):

```bash
git clone https://github.com/DOKOS-TAYOS/message-extraction-pipeline.git
cd message-extraction-pipeline
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt -c constraints.txt
.venv/bin/python -m pip check
```

Stop if installation or dependency checks fail. The following commands assume
the installed environment and the repository root; activation is unnecessary.

### Run the local offline demo

```powershell
.\.venv\Scripts\python.exe -m scripts.demo
```

```bash
.venv/bin/python -m scripts.demo
```

Keep this private, interactive terminal open. Choose a unique temporary demo
password with at least 16 printable ASCII characters when prompted; input is
hidden and the demo never prints the password. Do not reuse a real password.
Open <http://127.0.0.1:8000>, sign in and:

1. Enter a fictional order message (for example the tomato and milk messages above).
2. Open **Revisiones** after a few seconds. Select the corresponding catalog
   products and quantities, then save the reviewed order.
3. Open **Pedidos** and download the Excel snapshot. Check the reviewed rows.

The demo generates a synthetic 44-product catalog and example Excel template
in `demo-data/` if they do not already exist. It uses manual interpretation
and never calls an AI provider. The demo directory persists across launches;
do not overwrite existing data to repeat the example. Stop with Ctrl+C.
Do not expose the demo server or share its terminal credentials.

### Try the Windows desktop launcher (development preview)

On Windows with the standard Python installation including Tcl/Tk and the
virtual environment above, launch the per-user configuration window:

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop
```

Select **Iniciar**, then **Abrir panel**; **Credenciales locales** provides the
operator login. Demo mode is offline and requires no API key or administrator
permissions. The launcher also stores independent local and cloud AI settings,
supports a restart-only profile/mode change and uses Windows DPAPI for the
configuration. Connected mode requires your workbooks. Use a trusted signed
JSON adapter or one of the optional user-owned imports. The optional
[Outlook preview](docs/OUTLOOK.md) imports explicitly selected messages from a
dedicated folder using your own Microsoft app registration.
The [local EML import](docs/EMAIL_FILES.md) accepts messages downloaded from
Gmail or other email clients without a mailbox API or credentials. Both
mail previews require an affirmative purpose-specific authorization before
reading or contacting the provider; use fictional messages in these pilots.
See the [desktop guide](docs/DESKTOP.md) for details and limits. The optional
[WhatsApp Business preview](docs/WHATSAPP_DESKTOP.md) accepts signed test
webhooks via a separate local listener and your own external HTTPS tunnel.
The [desktop options](docs/DESKTOP_OPTIONS.md) configure optional speech
recognition and shared persistent call/token limits.
For a separate keyless local preview, add `--local-only` to the launch command.
This uses independent per-user data, accepts no external credentials and leaves
the ordinary local/cloud profile switch unchanged. See the [limits and setup](docs/DESKTOP.md#separate-keyless-local-preview).

It is a source-checkout development preview, not a Store package. Close the
launcher to stop the local service.

### Run the regression tests

From the same installed checkout (no real orders or live provider credentials):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

```bash
.venv/bin/python -m pytest -q
```

The offline demo and the test suite serve different purposes. Passing tests
does not establish real-order extraction quality or deployment acceptance.

### Choose a connected or persistent deployment

| Goal | Procedure and expected result |
| --- | --- |
| Local online trial with a Meta test number | [WhatsApp and AI trial](docs/LOCAL_WHATSAPP_DEMO.md): prepare separate test data, authorize paid API use, start the configured app, establish temporary HTTPS, test synthetic messages, then shut down the trial and tunnel. |
| Per-user Windows desktop preview | [Desktop launcher](docs/DESKTOP.md): graphical profile and mode configuration, local demo and signed JSON ingestion; no administrator or public endpoint required. |
| Native Windows installation | [Windows installer](docs/WINDOWS_LOCAL.md): obtain the reviewed installer, prepare private settings, install, verify the local panel and startup task; use the documented update/recovery/removal paths. The unsigned installer may be blocked by local policy. |
| Persistent VPS | [Installation and deployment](docs/INSTALLATION.md): prepare DNS, private configuration, catalog and template before starting Compose; verify the app and Caddy and complete the acceptance checklist. |
| Separately hosted panel | [Sites integration](docs/SITES.md): keep the Python backend running, use an independent private server-side API token, initially grant status-only access, and verify synthetic allow/deny and review flows before enabling order access. |

The desktop preview, connected trial, installer, VPS and Site are alternatives to the offline
demo, not automatic next steps. Never reuse demo credentials, expose the
loopback demo directly, or treat a Site as a verified standalone Python
runtime. Review permissions, privacy, costs and the shutdown instructions in
the selected guide before using any external service.

## How it works

```mermaid
flowchart TD
    A[WhatsApp / signed JSON bridge] --> B[Durable SQLite inbox]
    B --> C[Group messages by source and customer]
    C --> D[Local pseudonymization]
    D --> E[Task and AI provider]
    E --> F[Local restoration and validation]
    F --> G[Operator review when needed]
    G --> H[SQLite orders]
    H --> I[Excel or JSON export]
```

Messages are stored before the webhook is acknowledged. One worker groups them (5 seconds of inactivity by default, with a 60-second maximum span), sends a bounded request to the AI provider, and validates the structured result. Pending reviews do not block later inference for that contact. Dependent proposals use provisional context and require ordered approval or explicit reprocessing if stale. When automatic acceptance is explicitly enabled, only eligible nondependent proposals may skip manual review.

Sensitive identifiers such as DNI, CIF, IBAN and email are replaced locally with opaque tokens. The mapping never reaches the provider. Pattern-based masking does **not** guarantee removal of all personal information.

The design uses FastAPI and SQLite for the backend, with openpyxl for Excel support. The included HTML panel is a reference frontend; independent clients can use the authenticated operator API, including a separately hosted ChatGPT Site. Business rules and persistence remain in Python. Choose native Windows on a dedicated always-on PC, or Docker Compose with Caddy (HTTPS) on a VPS. No GPU, Redis, agents, frontend build or separate database service is required. Run only one application worker against each database.

## Which guide should I read?

| I want to… | Read |
| --- | --- |
| Install the software, locally or on a VPS | [Installation](docs/INSTALLATION.md) |
| Test real WhatsApp and AI on your computer without a VPS/domain | [Local online trial](docs/LOCAL_WHATSAPP_DEMO.md) |
| Install on an always-on Windows PC | [Native Windows installer](docs/WINDOWS_LOCAL.md) |
| Choose sources, providers, output and task instructions | [Runtime configuration](docs/CONFIGURATION.md) |
| Connect WhatsApp Business from scratch | [WhatsApp setup](docs/WHATSAPP.md) |
| Enable optional local CPU or explicitly authorized API voice transcription | [WhatsApp audio](docs/AUDIO.md) |
| Review orders and download the Excel | [Operator manual (Spanish)](docs/OPERADOR.md) |
| Use my own catalog and template | [Excel configuration](docs/EXCEL.md) |
| Compare AI models and measure errors/cost | [Evaluation](docs/EVALUATION.md) |
| Add email sources, change providers or extend the task | [Developer guide](docs/EXTENDING.md) |
| Monitor failures, readiness and operational logs | [Observability](docs/OPERATIONS.md) |
| Connect a separately hosted panel, including ChatGPT Sites | [Sites integration](docs/SITES.md) |
| Inspect live per-batch processing and privacy-safe traces | [Flow](docs/FLOW.md) |
| Maintain, back up or troubleshoot the server | [Operations](docs/DEPLOYMENT.md) |
| Understand data protection and production requirements | [Privacy](docs/PRIVACY.md) · [Security](docs/SECURITY.md) |
| Check tests and licenses | [Verification](docs/VERIFICATION.md) · [Dependencies](docs/DEPENDENCIES.md) |

Recommended order: run the free offline demo; choose the Windows or VPS deployment; configure a test source, catalog and output; evaluate the chosen model; then complete the supervised pilot. For external webhooks, native Windows requires a reachable public IP and DNS, not Cloudflare. Local JSON-only ingestion needs neither public DNS nor Caddy. Do not migrate the business's existing WhatsApp number before checking onboarding/coexistence options.

## Where to change the code

| Component | File |
| --- | --- |
| HTTP endpoints and operator pages | `app/main.py`, `app/templates/` |
| Optional operator API and telemetry | `app/operator_api.py`, `app/observability.py` |
| New input source or webhook | `app/sources.py`, `app/meta.py` |
| Privacy rules | `app/privacy.py` |
| Reusable AI pipeline and provider adapters | `app/pipeline.py`, `app/providers.py` |
| Prompt, context and response schema | `app/order_task.py`, `app/domain.py` |
| Deterministic order rules and review thresholds | `app/domain.py`, `app/order_safety.py` |
| Queue, retries and order storage | `app/worker.py`, `app/store.py` |
| Output formats and Excel mapping | `app/outputs.py`, `app/excel.py`, `config/mapping.json` |
| Environment and configuration | `app/settings.py`, `app/pipeline_config.py`, `.env.example`, `config/pipeline.example.toml` |
| Per-user Windows desktop configuration and lifecycle | `scripts/desktop.py`, `app/desktop_state.py`, `app/windows_dpapi.py`, `app/desktop_service.py` |
| Native installer and task lifecycle | `deployment/windows/`, `deployment/caddy_config.py`, `scripts/local_proxy.py` |
| Container deployment | `compose.yaml`, `Dockerfile`, `Dockerfile.caddy`, `Caddyfile` |
| Demo, evaluation and backups | `scripts/` |
| Regression tests | `tests/` |

The generic inference pipeline is reusable for other tasks. The order database, review interface and commercial rules are intentionally order-specific. See the developer guide for extension contracts and examples.

## Important operating limits

- One open order per source/customer pair. Close it at handoff. References to closed orders, simultaneous deliveries and missing conversational context need human handling.
- Incoming text by default; optional [local or explicitly authorized API WhatsApp voice notes](docs/AUDIO.md) are a development feature. The Windows desktop preview supports explicitly selected [Outlook mail](docs/OUTLOOK.md) via delegated Microsoft Graph and [local EML files](docs/EMAIL_FILES.md); this is not automatic mailbox monitoring or production acceptance. Direct Gmail OAuth, historical chat ingestion, other attachments and outgoing messages are not implemented. Multiple WhatsApp numbers under one Meta app and signed JSON bridges are supported.
- The model proposes changes; it can still miss orders or misunderstand meaning. Approximate matches, unsupported quantities/dates, repeated evidence, recognized instruction-injection patterns and configured SKU quantity anomalies require review. These heuristics are not complete semantic or attack detection. Keep `AUTO_ACCEPT=0` until a representative pilot passes the agreed quality gate.
- Excel/JSON downloads are **snapshots**, not exactly-once dispatch records. Exports include noncancelled orders and block while messages remain unresolved. Avoid importing the same snapshot twice. The template must have an empty mapped input area; complex Excel features need separate compatibility tests.
- One business, one operator credential, one worker. No built-in MFA, roles, high availability, automated ERP dispatch or complete data-erasure workflow.

## Costs and privacy

The default model is `gpt-6-luna`; use an API model ID available to your project. The optional fallback is disabled by default. Requests contain the current batch, current order and up to 25 catalog candidates, not the complete workbook or history. The panel shows recorded token usage, not the provider's final bill. Choose a supported cloud provider or a separately running local llama-server; see [runtime configuration](docs/CONFIGURATION.md). Costs depend on the provider, hosting and actual usage. See [OpenAI pricing](https://developers.openai.com/api/docs/pricing) and the privacy guide before using real data.

## License and contributions

Original code and documentation: [MIT License](LICENSE). Third-party dependencies retain their licenses; see [dependency inventory](docs/DEPENDENCIES.md).

This is an independent project, not affiliated with or endorsed by Meta, WhatsApp, Microsoft or OpenAI. Product names identify integrated services; no trademark rights are granted.

See [contributing](CONTRIBUTING.md), [security reporting](SECURITY.md) and [publication checklist](docs/PUBLICATION.md). The source-only launch, image redistribution and real-order pilot have separate gates in the publication checklist.
