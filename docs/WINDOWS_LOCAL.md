# Native Windows deployment (pilot)

This is the script-based installation path for an always-on, dedicated Windows
laptop. It does not need Docker, a VPS or Cloudflare. The application remains
ordinary Python; all application data and configuration live on the laptop.
The optional public reverse proxy is Caddy. This installation path must be
validated on a clean Windows machine before using real customer data.

## 1. Prepare the machine and configuration

Use a supported, patched 64-bit Windows installation. Install Python 3.12
or 3.13 **for all users** from [python.org](https://www.python.org/downloads/windows/).
Use the full path of the actual installed executable (not a Store alias).
If public ingress is required, download and verify an official recent
[Caddy](https://caddyserver.com/docs/install) Windows binary. The installer
does not fetch unverified binaries or change global execution policy.

Use a clean trusted checkout at the selected version. Prepare a private folder
outside the checkout with this structure:

```text
setup/
  .env
  pipeline.toml         (optional)
  instructions.txt     (optional)
  config/mapping.json  (optional; default mapping is used otherwise)
  data/catalog.xlsx
  data/template.xlsx   (required for Excel output)
```

Start from `.env.example` and `config/pipeline.example.toml`. Read
[CONFIGURATION.md](CONFIGURATION.md) for what belongs in each file.
Set `DEMO_MODE=0`, independent strong credentials and the actual source and
model configuration. Keep automatic approval disabled. Do not use the example
catalog for real orders. The installer fixes the installed data and mapping
paths to its private state directory. Use a relative `instructions.txt`
path for the optional bundled instructions. Protect the original setup
folder as well: copying it does not erase it.

## 2. DNS and network (only for public inbound webhooks)

If all inputs are local JSON adapters, omit Caddy and do not open router ports.
Otherwise:

1. Ask the ISP for a publicly reachable IPv4 address without CG-NAT. Dynamic
   public IPv4 is sufficient. Reserve a private LAN address for the laptop.
2. Use a subdomain under the organization's existing DNS domain or register
   a new domain. Set `DOMAIN` in the private dotenv file to the exact public
   hostname, e.g. `pedidos.example.com` (no scheme or path).
3. Point its A record at the public address. For dynamic IPv4, preferably
   configure the router's built-in DynDNS client. OVHcloud users can create
   a narrowly scoped [DynHost login](https://docs.ovhcloud.com/es/guides/web-cloud/domains/dns-dynhost)
   for that single hostname. If the router cannot update DynHost, install a
   trusted separate updater; do not put DNS credentials in the application.
   A static public IPv4 does not need an updater. Do not publish an AAAA record
   unless IPv6 routing and firewall have been deliberately configured.
4. Forward TCP 80/443 to the laptop. Never forward port 8000, RDP or llama-server.
   Do not expose the router's administration interface. Check that the ISP
   does not filter inbound HTTPS.

Caddy handles certificate issuance and renewal. The generated configuration
allows only exact configured public routes: WhatsApp GET/POST at /webhook and
explicitly selected JSON POST routes. All other paths receive 404. The panel
and operator API remain reachable only on localhost. No CDN is required.

## 3. Install

Open **Windows PowerShell 5.1 as administrator** in the checkout. Use actual
paths; the following are examples.

```powershell
.\deployment\windows\install.ps1 `
    -PythonExe 'C:\Program Files\Python312\python.exe' `
    -ConfigDirectory 'C:\Private\setup' `
    -CaddyExe 'C:\Tools\caddy.exe'
```

Omit `-CaddyExe` for local-only ingestion. Remote JSON bridge endpoints are
not exposed by default. To expose specific configured bridges, supply
`-PublicJson @('sales_email')` with Caddy. A separate approval is needed
for every additional public source.

The script creates a fresh installation under
`%ProgramFiles%\MessageExtractionPipeline` and private state under
`%ProgramData%\MessageExtractionPipeline`. It refuses to overwrite an
existing installation, state directory, task or firewall rule. It creates a
virtual environment, installs the repository's pinned binary dependencies,
checks the catalog and export configuration, generates and validates Caddy
configuration if requested, then registers startup tasks using the limited
LocalService account. The application binds to 127.0.0.1:8000. Only Caddy's
TCP 80/443 are permitted by the dedicated inbound firewall rule.

LocalService is a shared Windows identity; this profile assumes a dedicated
trusted laptop without untrusted services. Administrators manage the config
and data directories; an ordinary operator uses the local authenticated panel.
Review the effective ACLs before real data. The installer will not change
router settings, install a model, or modify global power settings.

## 4. Validate and operate

Run `deployment/windows/status.ps1` from an elevated PowerShell. A successful
registration is not proof of readiness; verify the local endpoint and log in
at <http://127.0.0.1:8000>. Disable suspension while connected to AC power,
prefer wired networking and configure Windows updates with an appropriate
maintenance window. The startup tasks restart on failure a bounded number
of times; they are not high availability.

From a different connection (e.g. mobile data), verify the public TLS
certificate and that `https://pedidos.example.com/` and
`https://pedidos.example.com/api/v1/orders` return 404. Validate the webhook
with a Meta test account as described in [WHATSAPP.md](WHATSAPP.md).
Test a signed JSON bridge if enabled, restart Windows, verify startup without
interactive login, and complete an approved business pilot. Never use real
customer data for connectivity diagnostics. Check Caddy diagnostics locally;
error logs may contain sensitive URLs or request metadata.

Edit `.env`, `pipeline.toml` and optional instructions under ProgramData
as an administrator, then restart the application task during a maintenance
window. Changes to exposed sources require a reviewed regeneration of the
Caddyfile as well; do not automatically publish a new source merely because
it was configured. Stop public ingress before changing the allowlist. Preserve
the old Caddyfile, remove it from its active name, run the installed launcher
with mode `proxy` and the same explicit `--public-json` options, then run
`caddy validate` before restarting the proxy.

The script `deployment/windows/unregister.ps1` stops and unregisters the
two named tasks and removes the dedicated firewall rule. It deliberately
preserves the program and state directories; it is not a data-erasure tool.
If setup fails after creating directories, inspect them before retrying.
Never remove a directory containing real orders just to reinstall. Use a
maintenance window and verified recovery copy before any manual upgrade.
A tested upgrade/uninstall workflow and graphical installer are not yet
provided by this pilot script.

## 5. For maintainers

The generic `deployment/caddy_config.py` renderer takes a DNS name, loopback
port and an explicit list of exact paths and HTTP methods. It has no order
dependencies. `deployment/windows/tasks.ps1` registers a startup task from an
executable, arguments and working directory. The remaining scripts compose
these utilities with the message pipeline's existing settings and launcher.
A future installer can package the same native Python application without
compilation or obfuscation. Do not duplicate its business rules in PowerShell.

Before shipping a GUI installer, validate installation, permissions, reboot,
updates, failure recovery, proxy route isolation, certificate renewal and
uninstallation with synthetic data on a clean Windows system. No real API
calls or business accounts are required for initial local tests.
