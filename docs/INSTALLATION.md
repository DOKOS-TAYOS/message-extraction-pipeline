# Installation from an empty machine

Choose the local trial if you only want to see the application working. For a real WhatsApp test on your computer without a VPS or domain, follow [the local online trial](LOCAL_WHATSAPP_DEMO.md). For a persistent installation, choose the [native Windows installer](WINDOWS_LOCAL.md) on a dedicated always-on PC or the VPS instructions below. No GPU is required for cloud inference; local model performance depends on the hardware.

## Local development or trial (no API calls)

Requirements: Git and Python 3.12 or 3.13. Clone the repository (authentication is only needed while access is restricted):

```sh
git clone https://github.com/DOKOS-TAYOS/message-extraction-pipeline.git
cd message-extraction-pipeline
python -m venv .venv
```

Activate `.venv` with `source .venv/bin/activate` on Linux/macOS or `.venv\Scripts\Activate.ps1` in Windows PowerShell. Then:

```sh
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m pip check
python -m pytest -q
python -m scripts.demo
```

Run the demo in a private interactive terminal and choose a unique temporary password with at least 16 printable ASCII characters when prompted. Input is hidden, the demo never prints the password, and startup is refused when hidden input is unavailable. Use the username `admin` and the chosen password to open `http://127.0.0.1:8000`. Enter a synthetic message, wait briefly, open Revisiones, select or correct the product and quantity, save and download. The demo never calls an LLM; it generates synthetic Excel files and stores state in `demo-data/`. Stop with Ctrl+C. Use a fresh demo directory if you want a clean dataset; never delete production data to reset a demo. Windows installs the pinned Python time-zone data automatically. The Docker build installs Alpine time-zone data.

## Local WhatsApp and AI trial

Follow [LOCAL_WHATSAPP_DEMO.md](LOCAL_WHATSAPP_DEMO.md) for the complete Windows setup: API billing, Meta test account, secrets, temporary HTTPS, both webhook subscriptions, and the first export. No VPS or purchased domain is needed for synthetic tests.

## Optional paid evaluation before deployment

Create a dedicated API project and scoped key on <https://platform.openai.com/>; enable billing, set alerts/limits appropriate to the project and check actual model availability. ChatGPT subscriptions do not include API billing. Use environment variables rather than a command-line argument for secrets. On Linux/macOS Bash:

```sh
read -rs -p 'OpenAI key: ' OPENAI_API_KEY; echo
export OPENAI_API_KEY
export DATA_DIR=demo-data
python -m scripts.evaluate approved_cases.jsonl --model gpt-6-luna --allow-paid-api
unset OPENAI_API_KEY
```

Use a different supported model ID if the project does not have the default. See [EVALUATION.md](EVALUATION.md) for the JSONL schema. On Windows, set the environment through a secure local mechanism and run the same Python module. `.env` is passed by Compose and loaded by standalone Python commands; explicit process environment values take precedence. Set `MEP_ENV_FILE` to an explicit private file path if needed. Restart the service after changes. Keep the dataset de-identified and do not commit it. `--allow-paid-api` deliberately enables external calls; no live benchmark was executed in development.

## Native Windows deployment

For graphical setup, updates and removal on a dedicated Windows PC, see
[WINDOWS_LOCAL.md](WINDOWS_LOCAL.md).
The optional Caddy proxy exposes only explicitly selected inbound routes;
no VPS or Cloudflare is required when the ISP provides reachable public IPv4.
The pilot installer is unsigned. Confirm compatibility with the target PC's security policy before proceeding; do not disable application control. Verify boot and any public ingress on the target machine before production use.

## Production server (CPU only)

### 1. Prepare the VPS

Create a cloud-provider account (for example [Hetzner Cloud](https://console.hetzner.cloud/)), verify billing and select a CPU-only instance in an approved region. Compare the current plan, IPv4, backup charges and tax before ordering. Provision a Linux VPS in an approved region (Ubuntu LTS or Debian stable; initially 1–2 vCPUs, 2 GB RAM, SSD; not a measured sizing guarantee). The business laptop only needs a browser. Set up SSH key authentication, OS updates, firewall and an authorized non-root administration account. Restrict SSH; allow HTTPS and HTTP for certificate issuance. Docker-published ports may bypass some host firewall rules: enforce the provider firewall and do not publish port 8000.

### 2. Install Docker

Install Docker Engine and the Compose v2 plugin using the official package instructions for [Ubuntu](https://docs.docker.com/engine/install/ubuntu/) or [Debian](https://docs.docker.com/engine/install/debian/). The Docker group is effectively root-equivalent; grant it only to a trusted administrator or use `sudo docker` for commands. These instructions use `docker compose` and assume the administrator has permission.

```sh
docker version
docker compose version
```

### 3. Configure DNS

Prefer a subdomain of the business's existing domain. If none is available, register a domain with an authorized registrar and check renewal costs. In the domain's DNS panel, set the DNS A record for `orders.example.com` to the VPS IP; add AAAA only if IPv6 is correctly routed. Ensure the domain is under the business's control, and ports 80/443 are not already occupied.

### 4. Configure the application

Clone the repository on the VPS. If repository access is restricted, use an authorized read-only deploy key or another appropriate GitHub credential. Do not copy your personal access token into files or Git remotes. From the repository directory create the private settings and data directory:

```sh
umask 077
cp .env.example .env
mkdir -p data
chmod 600 .env
```

Edit `.env` locally on the server. Set `DOMAIN`, `DEMO_MODE=0`, `AUTO_ACCEPT=0`, a strong unique admin password, `CSRF_SECRET` (32+ characters), API key/model/provider and the source configuration. Generate independent random secrets with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. For Meta values see [WHATSAPP.md](WHATSAPP.md); for email bridges and other providers see [EXTENDING.md](EXTENDING.md). Do not reuse example values or commit `.env`. If sending sensitive data to a regional model endpoint, verify account eligibility and legal/contractual configuration first.

### 5. Supply the catalog and template

Copy the trusted `catalog.xlsx` and blank `template.xlsx` to `data/` securely (JSON output does not require the latter). Adjust `config/mapping.json` to match the actual sheets, columns, row range and input capacity. Back up originals. See [EXCEL.md](EXCEL.md). The application container runs as UID/GID 10001; give it access to the dedicated data directory, not the rest of the host.

```sh
sudo chown -R 10001:10001 data
sudo chmod 700 data
sudo chmod 600 data/catalog.xlsx
# Run only when using XLSX output:
sudo chmod 600 data/template.xlsx
```

### 6. Start the application

Run:

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 app
docker compose logs --tail=100 caddy
curl -fsS https://orders.example.com/health
```

Do not run bare `docker compose config` in shared logs, as it can expose secrets. Caddy serves HTTPS on the domain and proxies to the internal application. `/health` checks database access only. Open the domain in a browser and confirm the dashboard requests credentials. Validate login, real Excel compatibility, a signed test webhook, queue/review, export and backup before connecting production traffic. Protect the operator dashboard with MFA at an external identity proxy or VPN where appropriate, leaving only signed webhook routes accessible for Meta/bridges; built-in authentication is HTTP Basic over TLS.


### 7. Connect and test WhatsApp

Connect the test source and later the production source following [WHATSAPP.md](WHATSAPP.md). Follow the quality gate in [PRIVACY.md](PRIVACY.md) and [EVALUATION.md](EVALUATION.md). Do not enable `AUTO_ACCEPT=1` without a documented pilot.

## Before switching to real messages

Complete this checklist on the intended deployment, using synthetic or approved test data before connecting real traffic.

- [ ] The selected installation is permitted by the target machine's security policy and responds locally or through its approved operator endpoint.
- [ ] For Windows, confirm automatic startup after an authorized reboot, before interactive login. Verify that stop/start and recovery work and that updates preserve existing data.
- [ ] For external webhooks, confirm public DNS, HTTPS certificate issuance and renewal configuration, and route isolation from a separate network. For Windows, the panel and local AI must remain private.
- [ ] The selected test source delivers a signed webhook or authenticated JSON event and a proposal appears in the review panel. Test the actual selected AI provider and model with approved examples; verify latency, cost and accuracy.
- [ ] Keep a documented manual order-handling procedure for outages.
- [ ] The real catalog and template have passed the checks in [EXCEL.md](EXCEL.md).
- [ ] A backup was created and a restoration was tested.
- [ ] The legal/privacy review and quality gate have been completed.
- [ ] The operator knows how to correct, cancel and export orders; `AUTO_ACCEPT=0`.

## Update and rollback

Keep a record of the deployed commit and dependencies. During a maintenance window, preserve the existing `.env`, catalog, template, mapping and encrypted off-host database backups. Confirm no unresolved work will be lost. Fetch and review the desired Git commit, run tests and a dependency audit in an isolated environment, then rebuild:

```sh
docker compose exec -T app python -m scripts.maintenance backup /data/backups
git status --short
git pull --ff-only
docker compose up -d --build
docker compose ps
```

Check for changes to config, dependency compatibility and migrations before updating. Recreate rather than only restart when `.env` changes: `docker compose up -d --force-recreate app`. Do not run two app replicas on the same SQLite database. Keep the previous verified commit and image available. If rollback is needed, stop ingestion/application in a coordinated maintenance window, restore the matching software/configuration, restore the database **only** if necessary after reconciling newer orders, and verify with the operator. Never overwrite the database during an active worker. See [DEPLOYMENT.md](DEPLOYMENT.md) for recovery, monitoring and backup retention.

A synthetic local trial through Meta, a temporary HTTPS tunnel and paid inference was reported successful by the maintainer. A production Windows PC or VPS and business account have separate acceptance requirements. See [VERIFICATION.md](VERIFICATION.md) for the scope of prior container and integration tests.
