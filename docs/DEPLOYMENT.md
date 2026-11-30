# Deployment and operations

For a synthetic local trial without a server or domain, follow [LOCAL_WHATSAPP_DEMO.md](LOCAL_WHATSAPP_DEMO.md). For a new server, follow [INSTALLATION.md](INSTALLATION.md). For Meta account creation, test numbers, callback setup, WABA subscriptions and safe production onboarding, follow [WHATSAPP.md](WHATSAPP.md).

## Prerequisites

- A small European VPS (initial planning assumption: 1–2 vCPU, 2 GB RAM, SSD), Linux, Docker Engine and Compose. No GPU needed. Real throughput and memory have not been load-tested.
- Domain pointing to VPS, ports 80/443 accessible, SSH restricted. Apply OS security updates. Use disk encryption or provider equivalent and protect backups.
- Meta Cloud API and OpenAI project approved for the intended data processing. Complete `PRIVACY.md` before receiving real messages.

## Configure and run

1. Copy `.env.example` to `.env` and set the domain, real credentials and model. Keep `AUTO_ACCEPT=0`. Generate independent secrets with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and restrict `.env` permissions (`chmod 600 .env`). Never commit it or paste it into logs. Use strong operator credentials.
2. Create `data/`. Put trusted copies of `catalog.xlsx` and the blank `template.xlsx` in it. Adjust `config/mapping.json` as described in `EXCEL.md`. The app container uses UID/GID 10001; on Linux set `sudo chown -R 10001:10001 data` and `sudo chmod 700 data` (keep originals separately).
3. `docker compose up -d --build`; `docker compose ps`; `docker compose logs app`. Caddy serves HTTPS and the app is not published directly on the host. Check `https://YOUR_DOMAIN/health` and authenticate to `/`. If startup fails, verify permissions, Excel paths, mapping and environment. Keep access logs disabled or redact sensitive query strings; the webhook verification token travels in the verification URL.
4. In Meta, configure the HTTPS callback `https://YOUR_DOMAIN/webhook`, verification token (`META_VERIFY_TOKEN`), and subscribe to the `messages` field for the intended WhatsApp Business Account. `META_APP_SECRET` is the app secret used for HMAC verification; `META_PHONE_ID` is the actual phone number ID, not the phone number. Do not reuse the verify token as the app secret. Follow the [official platform documentation](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview). The program has no access-token use for sending messages because it only receives webhooks. Confirm number onboarding/coexistence and permissions in the real Meta account.
5. In a test number/account first, send representative texts, duplicates, corrections, queries, and cancellations. Confirm webhook acknowledgements, review, Excel output and backups. Keep approval manual until the acceptance process succeeds.

Additional source names, signed JSON bridges, provider selection and JSON output are documented in [EXTENDING.md](EXTENDING.md). A JSON-only deployment still requires the order catalog but not `template.xlsx`. Native mail connectors and independent Meta app routes are not included.

`OPENAI_BASE_URL` allows the standard or European endpoint; the latter requires actual eligible project setup, not just a URL switch. Use the model actually enabled in the API project. Do not assume a consumer ChatGPT subscription includes API usage.

## Routine operations

See [OPERATIONS.md](OPERATIONS.md) for readiness probes, logs, outage recovery and alerting; see [SITES.md](SITES.md) for the optional separately hosted operator panel.

- Keep a single app process/replica; restart with `docker compose restart app`; configuration changes in `.env` require `docker compose up -d --force-recreate app`. The worker recovers in-flight jobs at startup. Never run a second copy on the same database. Catalog changes: back up first, stop the app, preserve all used SKUs and units, replace the catalog, restart and review exports. Historical product names are looked up in the current fixed catalog.
- Schedule encrypted **off-host** backups from the VPS, not simply a directory on the same disk. Example local SQLite online backup (use as the first stage of that process): `docker compose exec -T app python -m scripts.maintenance backup /data/backups`. For the optional age-encrypted snapshot and checked restore commands, see [OPERATIONS.md](OPERATIONS.md#optional-encrypted-database-backups). Preserve catalog, template, mapping and configuration separately. Never publish backups. Restore drill: stop app, restore validated backup as `data/orders.sqlite3`, remove old `-wal` and `-shm` files only while stopped, check ownership and restart. Verify test exports. Keep multiple generations with retention.
- Once a written retention period is approved, schedule e.g. `docker compose exec -T app python -m scripts.maintenance purge-text --days 30` (30 is an example, not a legal requirement). This clears processed message bodies and model outputs, not message IDs, customer/order/audit records or backups. It is not a complete deletion or secure-erasure tool. Do not purge unresolved messages.
- Monitor `/health`, the pending queue, review count, restart frequency, disk space and provider spend. `/health` checks database access, not Meta/OpenAI availability. An operator must refresh the panel and handle reviews; no alerting system is included. For a prolonged API outage, pause rollout and manage orders manually.
- Enable `AUTO_ACCEPT=1` only after documented model evaluation and operator approval; revert to `0` if quality regresses. An uncertain primary-model result remains in review even if fallback finds a plausible interpretation. To disable fallback, keep `OPENAI_FALLBACK_MODEL` empty.

## Remaining deployment work

Isolated Compose verification covers local HTTPS, health, data persistence and restore. The full deployment and supervised pilot still need validation on the intended server. See the [publication audit](PUBLICATION.md) for the image findings. Review package and image vulnerabilities (including transitive dependencies and base images), pin a tested image digest if needed, run the CI and Docker build in the intended environment, then complete the real end-to-end pilot. The application uses a single HTTP Basic credential over HTTPS; for higher sensitivity, place the operator interface behind a VPN or identity proxy with MFA without restricting `/webhook`. Implement a documented access and rotation policy.

## Image maintenance

The application uses the digest-pinned official Python Alpine image and Caddy
uses a digest-pinned official Caddy image. Update each tag and digest together,
build with docker compose build --pull --no-cache app, then pull Caddy and
scan both exact images. The no-cache rebuild refreshes the Alpine Kerberos, OpenSSL and zlib patches and time-zone data. Review the [image audit](VERIFICATION.md) and CI
SBOMs before deployment. The application runs as UID 10001. Both root
filesystems are read-only and only Caddy retains the low-port capability.
Keep the application data and Caddy certificate volumes writable.

Restore into a separate data directory first. Start an isolated stack and
verify health and a known export before a production restore. Stop the live
app before replacing its database. Retain the pre-restore database and
sidecar files together for rollback.
