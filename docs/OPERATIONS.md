# Observability and failure recovery

The application retains its one-process, one-worker, SQLite architecture.
No external monitoring stack or paid health-check inference is required.

## Configuration and local logs

Set values in a private .env copied from .env.example, or save the already
configured shell once with `python -m scripts.save_env`. The command refuses
to overwrite an existing file. Standalone Python loads .env from the current
directory; explicitly set MEP_ENV_FILE to select a private file elsewhere.
Explicit process environment values win, and values are not interpolated by
the Python loader. Restart with a fresh shell after editing the file if old
environment overrides remain. Compose reads the same standard dotenv syntax
and overrides DATA_DIR with /data. Do not commit real credentials, even in
a private repository. Restrict file and directory permissions (Windows ACLs
are not set by Unix-style file modes).

Run `python -m scripts.run` to start the local loopback service. In addition to
the console, operational messages are written to DATA_DIR/logs/operations.log
with 5 MB rotation and three backups. The original Uvicorn factory command
still works, writing events to the console. Access logs stay disabled:
a webhook verification query contains a secret. Docker Compose captures
stdout/stderr with 10 MB rotation and three files per service. On the VPS use
`docker compose logs --tail=100 app`; do not enable raw HTTP access logging
without a privacy review.

Events contain timestamps, generated request IDs, registered route templates,
HTTP status, elapsed time, accepted message counts, job ID, attempt and fixed
failure codes (including HTTP status, timeout, network and storage failure).
They never deliberately include raw requests, message text, credentials or
provider error bodies. Do not publish logs; operational metadata and startup
errors still require review before sharing. The authenticated Estado panel
shows the last 50 events and counters since startup. Durable queue counts and
oldest unresolved ages are read from SQLite. The authenticated API exposes
the same status. Process counters and last provider status reset after restart;
rotate and export logs securely if longer retention is required.

## Health, readiness and external alerts

- GET /health checks that the database's job table is accessible.
- GET /ready returns HTTP 200 when the database and worker are responding;
  otherwise 503. A heartbeat older than 180 seconds is not ready. During a
  lengthy call a worker may be marked stale; do not automatically start a
  second worker. A disabled worker is not ready.
- The last provider observation is separate: unknown before an actual call,
  last_ok or last_error afterwards. An earlier success is not a live uptime
  guarantee. An outage in OpenAI does not prevent accepted inbound messages
  from being durably stored. An idle account is not proof that Meta is down.
- /status is protected by existing operator authentication. The optional
  /api/v1/status uses an independent bearer secret.

From a separate computer or monitor, run:

~~~sh
python -m scripts.check_health https://your-service.example
~~~

It exits 0 only if the readiness endpoint returns ready; otherwise 1,
including network errors, invalid responses and non-200 codes. Loopback HTTP
is permitted for local checks. Configure a separate uptime-monitoring service
or scheduler to run the check periodically and notify the responsible
operator on repeated failures and recovery. It must run independently of the
host being checked: a stopped PC cannot report its own outage. No external
monitor, alert destination or scheduler is provisioned automatically.
Do not use a monitor that probes the AI API on every poll.

## Failure handling

| Failure | Existing or added behavior | Operator response |
| --- | --- | --- |
| Backend or tunnel unreachable | Meta receives no successful acknowledgement; delivery retries depend on Meta's actual policy | External probe alerts; restore network, app and callback, reconcile gaps with source; never claim unlimited replay |
| SQLite unavailable | Webhook is not acknowledged as successful if storage fails; readiness fails | Check disk, permissions and backup; restart only after resolving the cause |
| Worker interruption | Durable jobs recovered at startup; an unexpected loop failure triggers recovery before the next claim | Review logs and heartbeat; ensure one process per database |
| Primary model 429, timeout, network/API outage, billing or authentication error | Durable shared pause; accepted messages stay queued and the first eligible batch retries after the deadline, even after restart | Check the persistent alert, provider status, configuration and billing; processing resumes on a successful primary request |
| Invalid model output or quantity | Existing deterministic validation and manual review | Review and correct rather than bypass |
| Export error or pending work | Export refuses unresolved messages or incompatible template | Resolve the queue, correct template and retry |
| Process or VPS shutdown | Compose restart policy restarts an exited container; startup recovers processing jobs | Docker healthcheck marks unhealthy but does not itself restart an unhealthy process; external operator/monitor must intervene |

Never run two workers on the same SQLite database. Recovered attempts can
repeat a paid inference request; orders are protected by transactional
attempt/base checks and messages by their source IDs. The design is not a
distributed exactly-once inference system. Back up the database and catalog,
mapping and template, test restoration, and follow [DEPLOYMENT.md](DEPLOYMENT.md).

## Acceptance drill (synthetic data only)

1. Start and verify /health, /ready and Estado. Send an inbound test message,
   check received/accepted counts, model timing and review; reject a duplicate.
2. Stop the process; check an independent probe returns unavailable. Restart
   with the same database and secrets and verify readiness. Do not change the
   temporary callback unless the tunnel URL changed.
3. In an isolated test instance with a mocked provider, simulate timeout, 429,
   unavailable database and interrupted processing; run pytest. Never use real
   customer traffic or intentionally invalidate shared production credentials.
4. Verify no raw text, secret or query string appears in operational events.
   Test access denial without the API bearer token.
5. Restore a synthetic backup to a separate database and verify export.

These are operational acceptance requirements, not claims of tested live
outage or configured external alerts.

## Optional local safety limits

Existing .env files and start commands remain valid. The default operator
limits are AUTH_FAILURES_PER_MINUTE=30 and OPERATOR_REQUESTS_PER_MINUTE=600.
Set a value to 0 only deliberately (e.g. behind a managed rate limiter).
If 429 occurs, wait for Retry-After and check whether multiple clients
share a proxy address. Do not retry mutations automatically.

For a small trial, consider AI_DAILY_CALL_LIMIT=100 (set explicitly in .env)
and a monthly limit appropriate to the budget. AI_DAILY_TOKEN_LIMIT and
AI_MONTHLY_TOKEN_LIMIT are soft thresholds based on recorded usage, not
hard spending caps. Counters survive restart. Limits default to 0 (disabled).
When the local budget is exhausted, pending jobs stay queued and the budget
is checked again at most once per minute (UTC calendar limits remain in
force). No API call is made unless the budget reservation succeeds.
Request-specific processing errors still use the bounded per-job retry
allowance and manual review. Explicit reprocessing renews that allowance
without resetting the monotonic attempt identifiers used by stale-attempt
guards and traces.

## Durable inference recovery

A shared SQLite pause is opened on primary inference transport errors,
HTTP 408, 429, 5xx, authentication/permission errors, unavailable model or
endpoint (404), and recognized billing errors. The affected job is returned
to the queue in the same transaction. New messages are still accepted and
deduplicated; no other job is claimed until the next retry deadline. Outage
deferrals do not consume the per-message retry allowance. The single worker
then retries a real eligible job, not a separate paid health probe. A
successful primary inference clears a provider pause; a successful local
budget reservation clears a budget pause. It survives restart; changing
credentials or configuration does not erase the existing retry deadline.
Readiness retains its database/worker semantics.

Known OpenAI billing codes (including credit_balance_exhausted,
insufficient_quota and enforced spending/usage limits) are distinguished from
rate limits. Anthropic HTTP 402/billing_error and its documented low-credit
response are also classified. Unknown HTTP 429 responses are labelled
rate_limit_or_quota, not confirmed exhaustion. Only allowlisted codes or
generic HTTP statuses enter logs and status; raw response bodies do not.
Provider-specific codes are not universally standardized.

Default delays are 30 seconds, doubling to a maximum of 900 seconds for
transient errors, and 900 seconds for billing, authentication and
configuration errors. A valid Retry-After header can extend the delay
(up to 86400 seconds for safety). The intervals can be changed through
AI_RECOVERY_TRANSIENT_SECONDS, AI_RECOVERY_MAX_SECONDS and
AI_RECOVERY_ACTION_SECONDS (or the corresponding pipeline TOML keys
recovery_transient_seconds, recovery_max_seconds, recovery_action_seconds
under [ai]). The transient base must be at least 5 seconds and no greater
than the maximum; the action interval must be at least 60 seconds; all
intervals are capped at 86400 seconds.
The authenticated Estado and Flujo pages display the persistent reason,
waiting-message count and retry deadline. The status/flow APIs expose the
same metadata for Sites. A prolonged error requires operator attention;
a request-specific 5xx repeatedly misclassified by the provider may hold
the shared queue. Existing reviews remain actionable. An optional fallback
failure retains the primary proposal for review instead of retrying it.

Non-provider failures still follow the existing bounded job retry and
manual review path. The durable inbox retains text and pending audio
metadata; it does not archive original media bytes. Prolonged outages can
outlast upstream media availability. Storage failure or an unreachable
webhook cannot guarantee receipt; independent monitoring and reconciliation
remain necessary. No external alert delivery is provisioned.

TEXT_RETENTION_DAYS defaults to 0. After agreeing a retention policy,
a positive value runs the existing resolved-text purge at worker startup
and at most once per 24 hours thereafter. Pending jobs, message IDs and
approved orders remain. No automatic backup or export deletion occurs.

## Optional encrypted database backups

Normal startup does not need any extra software. Install
[age](https://github.com/FiloSottile/age) separately on the machine that
runs maintenance (on Windows, use the official release; on Debian/Ubuntu,
the distribution package is suitable). Run age-keygen once on a trusted
machine, save the identity in protected offline storage, and copy only
the public recipient to the backup machine.

```sh
age-keygen -o /path/to/offline/backup-identity.txt
age-keygen -y /path/to/offline/backup-identity.txt
python -m scripts.maintenance backup-encrypted /path/to/private/backups --recipient age1YOUR_PUBLIC_RECIPIENT
python -m scripts.maintenance integrity-check
python -m scripts.maintenance restore-encrypted /path/to/private/backups/backup.sqlite3.age /path/to/private/restored.sqlite3 --identity /path/to/offline/backup-identity.txt
```

Replace the example paths and recipient. Never store the private identity
in the repo, pass its contents as a command argument or leave it next to
the backups. On Windows, use your private user directory and appropriate
ACLs. The encrypted backup does not require the private identity; the
restore does. Ordinary failed outputs are removed. A sudden process kill
can leave an incomplete file; only count a backup as recoverable after
testing decryption and restore. Back up catalog, template and settings
separately using protected storage. The existing plaintext backup command
is still available for an encrypted volume or controlled local recovery.

The encrypted backup snapshot is held in memory (default maximum SQLite
size 128 MiB, configurable with --max-mib up to 1024). Peak RAM can exceed
the snapshot size because SQLite and Python both hold copies. Use the
default only on a host with enough free memory; the command refuses larger
databases. Plaintext may be present in memory/swap, so encrypt the host
volume and swap. Schedule this command with the OS if needed, copy the
encrypted output off-host, and test restoration before relying on it.
The optional age binary is not installed in the app container; run the
command in a trusted maintenance environment with access to the data
volume and the normal Python dependencies. No background backup service
is started by the app.
