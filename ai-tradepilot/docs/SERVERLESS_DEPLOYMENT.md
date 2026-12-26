# Scheduled TradePilot deployment

The local Docker deployment defaults to `TRADEPILOT_RUNTIME_MODE=local`. It starts WebSocket ingestion and the existing agent, research, paper and optional Telegram workers. The local API and Telegram worker accept both revision `0008_telegram_notifications` and the additive `0009_scheduled_cloud`. Scheduled cloud requires revision `0009_scheduled_cloud`.

Scheduled cloud is research-only. The GitHub worker uses Upstox REST, PostgreSQL and the Telegram outbox. The API starts no continuous workers and has cloud authentication disabled by default. Ollama remains available locally. Cloud Telegram sends notifications only. The existing local bot continues to handle interactive commands while it owns the destination.

## Owner setup and approval gates

### Phase 15A manual staging verification

After approval, apply the worker patch to a branch allowed by the `phase11b-staging`
GitHub environment and already excluded from Vercel deployments. Keep
`CLOUD_SCHEDULE_ENABLED`, `CLOUD_MONITOR_ENABLED`, and
`CLOUD_TELEGRAM_ENABLED` unset or `false`, and leave stock scanning disabled for this check.
Use the existing staging worker login and CA. Set `CLOUD_FRONTEND_ORIGIN` to the staging UI's
exact HTTPS origin without a trailing slash, path, query, or fragment. Store the current
read-only market data token in `CLOUD_UPSTOX_ANALYTICS_TOKEN`. The optional
`CLOUD_UPSTOX_ANALYTICS_EXPIRES_ON` may be empty or an ISO date. Empty Telegram credentials
are accepted when delivery is disabled.

Dispatch the storage audit first and check that it reports verified TLS, the expected worker
role and a running agent. Then dispatch research with Telegram delivery disabled.

```bash
gh workflow run scheduled-research.yml --ref "$WORKER_REF" -f operation=storage
gh workflow run scheduled-research.yml --ref "$WORKER_REF" -f operation=research -f send_telegram=false
gh run list --workflow scheduled-research.yml --limit 5
gh run watch RUN_ID --exit-status
```

Set `WORKER_REF` to the approved branch. A verified day without a market session, or a
closed session whose due research is already reconciled, can return `status: skipped`.
During a verified open session, repeat the dispatch after a completed 15-minute candle to
check processing and repeat it for that same candle to check deduplication. For a failed
run, use the JSON `stage`, `category`, and any `fields` to check the staging configuration.

### Initial setup and later activation

1. **Create a separate staging project** on Supabase Free. Verify the repository's GitHub compute allowance and that the Vercel project qualifies for Hobby. Disable the Supabase Data API for this project before loading trade data. Use an empty `public` schema and keep transfer artifacts private. Follow [Cloud recovery](CLOUD_RECOVERY.md) to restore the filtered export. Run `cd apps/api && alembic upgrade head` with staging administrator settings and verify revision `0009_scheduled_cloud`.
2. **Create distinct PostgreSQL logins** in staging with `CREATE ROLE tradepilot_cloud_worker LOGIN;` and `CREATE ROLE tradepilot_cloud_api LOGIN;`. Set passwords interactively with `\password tradepilot_cloud_worker` and `\password tradepilot_cloud_api` in `psql`. Apply `infrastructure/cloud/grants.sql` as the staging owner. Use the exact pooler endpoints and user format in the Supabase Connect dialog, normally `role.project-ref` in session mode. Neither application role should own tables or have role-management privileges. Keep the administrator login out of the runtime environment.
3. **Configure GitHub staging**, after authorizing the workflow to be pushed. Create a GitHub environment named `phase11b-staging`. Add environment secrets `CLOUD_DB_USER`, `CLOUD_DB_PASSWORD`, `CLOUD_DB_CA_CERT`, and `CLOUD_UPSTOX_ANALYTICS_TOKEN`. The worker password must have at least 20 characters. In Supabase, open **Database Settings → SSL Configuration → Download Certificate**. Paste the full downloaded CA PEM, including the BEGIN and END lines, into `CLOUD_DB_CA_CERT` as plain multiline text. Restrict this GitHub environment to the approved deployment branch. [Supabase SSL configuration](https://supabase.com/docs/guides/database/psql) Put `CLOUD_DB_HOST`, `CLOUD_DB_PORT` (typically `5432` for session mode), `CLOUD_DB_NAME`, and `CLOUD_FRONTEND_ORIGIN` in the environment variables. Use an HTTPS origin. Leave the repository variable `CLOUD_SCHEDULE_ENABLED` unset and leave `CLOUD_TELEGRAM_ENABLED` unset. Use the current analytics token with read-only market endpoint access.
4. **Run the workflow manually**, operation `storage` first, with **send_telegram** left unchecked. This path only runs the read-only storage CLI and receives no Telegram or Upstox credentials. The step first runs `python -m app.cloud.storage --check-only`, then emits the storage report. Storage needs the DB settings and CA; it does not use `CLOUD_FRONTEND_ORIGIN`. Research still needs this variable as an HTTPS origin. Verify the database report succeeds before choosing `research` during a verified session. The preflight stops the job before dependency installation if DB configuration or the CA is missing or invalid. The restored agent must be running for the research worker to process slots. Use the staged authenticated Agent UI to start it, or as staging owner run the following against the restored agent singleton:
   ```sql
   UPDATE public.agent_state SET mode = 'running', runtime = '{}'::jsonb, heartbeat = NULL;
   ```
   If the restore has no agent row, start it through the staged Agent UI to create one. The worker always uses NIFTY, BANK NIFTY and 15-minute candles. Check storage, exact candle inputs, auth failures, late runs and a missed-slot replay. A past-day reconciliation with `--date YYYY-MM-DD` is limited to the six preceding IST dates and does not send Telegram messages.
5. **Check Actions usage before enabling automation.** Record billed minutes for warm and cold research runs, close, and the watchdog. In a 23-weekday month the workflow schedules up to 667 research jobs and 184 watchdog jobs. At two and one billed minutes respectively, that is 1,518 minutes before manual runs, retries and other repositories. Check account-wide usage in Billing and use a zero-overage Actions budget with stop usage where the account supports it. The pip download cache saves downloads, while runners still install packages on every job. [GitHub metering](https://docs.github.com/en/actions/how-tos/monitor-workflows/view-job-execution-time)
6. **Cut over the Telegram destination.** Stop the local Compose Telegram service and persist `TRADEPILOT_TELEGRAM_ENABLED=false` in its private environment before setting the repository variable `CLOUD_TELEGRAM_OWNER=cloud`. Add `CLOUD_TELEGRAM_BOT_TOKEN` and `CLOUD_TELEGRAM_CHAT_ID` as secrets in `phase11b-staging`. Dispatch `telegram-test` with scheduled delivery disabled. It sends only the labelled cloud test and uses the GitHub run ID as its deduplication key. Verify the private chat and the persisted sent row before enabling scheduled delivery. A copied outbox retains its original destination binding. Use a disposable database to test with a different destination.
7. **Test the API and frontend in a protected preview** only after owner approval. The Vercel backend project root is `apps/api`. The FastAPI entrypoint is declared in `pyproject.toml`. Configure the backend with the API login role, the cloud environment example, and `TRADEPILOT_CLOUD_API_ENABLED=false` initially. Verify TLS and readiness, then enable authentication for the approved preview. Configure the existing frontend preview's `TRADEPILOT_API_ORIGIN` to reach the backend, using an approved protected routing setup. Set the backend's `TRADEPILOT_FRONTEND_ORIGIN` to the exact HTTPS frontend origin. Verify same-origin login, strict secure cookies, CSRF, authenticated reads, and blocked writes before considering exposure. [Vercel FastAPI deployment](https://vercel.com/docs/frameworks/backend/fastapi)
8. **Enable the verified paths.** Set the repository variable `CLOUD_SCHEDULE_ENABLED=true` after a successful research dispatch. Set `CLOUD_MONITOR_ENABLED=true` to independently schedule the read-only watchdog. Enable failed-workflow notifications in GitHub Actions. Set `CLOUD_TELEGRAM_ENABLED=true` only after the sender cutover and test. Set the optional environment variable `CLOUD_UPSTOX_ANALYTICS_EXPIRES_ON` to the token's expiry in `YYYY-MM-DD` format. The worker checks both indexes' quote access pre-market and alerts within 14 days of the configured expiry on verified session days.

### GitHub activation commands

Run these from a checkout as a GitHub account with access to `velmirai/tradepilot-ai`. Use the GitHub UI or standard input for secrets, keeping values out of shell history.

```bash
gh api user --jq .login
gh repo view --json defaultBranchRef,viewerPermission
gh variable list
gh variable list -e phase11b-staging
gh secret list -e phase11b-staging
gh workflow run scheduled-research.yml --ref main -f operation=storage
gh workflow run scheduled-research.yml --ref main -f operation=research -f send_telegram=false
gh run list -w scheduled-research.yml
gh variable set CLOUD_SCHEDULE_ENABLED --body true
gh workflow run scheduled-research.yml --ref main -f operation=monitor
gh variable set CLOUD_MONITOR_ENABLED --body true
```

After stopping local Telegram and making the local environment change:

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml stop telegram
gh variable set CLOUD_TELEGRAM_OWNER --body cloud
gh workflow run scheduled-research.yml --ref main -f operation=telegram-test
gh variable set CLOUD_TELEGRAM_ENABLED --body true
```

Inspect each run with `gh run view RUN_ID --log`. The storage check confirms schema, role grants, Agent mode and verified TLS. Compare the worker and API database identities using the same session-pooler host, port, database and Supabase project reference. The two PostgreSQL roles are deliberately distinct. For end-to-end acceptance, compare the latest completed slot and heartbeat in the worker logs with the same records in the authenticated mobile Agent view and outbox after switching off the laptop.

## PostgreSQL and CLI

Source a private environment file or use a secret manager. [.env.cloud.example](../.env.cloud.example) lists the supported variables. Scheduled cloud requires `verify-full` outside tests. GitHub Actions requires the Supabase CA secret. The preflight writes it to a mode-`0600` file under `RUNNER_TEMP` and passes only its path as `TRADEPILOT_POSTGRES_SSLROOTCERT`. A cleanup step removes it. For a manually started backend, set that variable to the trusted PEM path. A certificate or hostname verification failure blocks the connection. Use the pooler hostname exactly as shown in the Supabase Connect dialog. Use the IPv4 session pooler for staging. Transaction mode disables psycopg prepared statements and must be verified separately. [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres)

From `apps/api`:

```bash
python -m app.cloud.research --no-send
python -m app.cloud.storage --diagnostics-days 7 --candles-days 90
```

On a normal NSE weekday, GitHub triggers at 9:05 AM and 9:15 AM IST, about one minute after each completed 15-minute boundary, with a 3:35 PM report tick and a 3:50 PM recovery tick. The verified Upstox calendar controls whether a market event can be emitted. The daily report is eligible five minutes after the last verified session ends. An independent GitHub trigger checks heartbeat freshness during ordinary NSE hours and checks the closing tick and persisted Telegram report delivery at 3:45 PM. The watchdog raises a failed workflow even if research never starts. A GitHub-wide scheduling outage can delay both triggers.

GitHub schedules run from the default branch. GitHub may delay or drop runs, and pending jobs in the same concurrency group may be replaced. A 9:15 AM trigger therefore gives best-effort delivery. Special sessions outside the weekday trigger windows require manual dispatch around the session boundaries. The worker can reconcile the current day and up to six prior dates. Late slots can reconcile evidence and outcomes. Only a timely current slot can issue a current research candidate. Telegram retries definite rate-limit responses. An ambiguous cloud send or abandoned in-flight lease becomes a terminal `delivery_unconfirmed` event to avoid blind resends. Review such events in the outbox. [GitHub schedule limitations](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Diagnosing a manual storage failure

In the `phase11b-staging` environment, use the host and port from the Supabase **Session pooler** Connect panel. Set `CLOUD_DB_USER` to `tradepilot_cloud_worker.<project-ref>` with the actual project suffix. Set `CLOUD_DB_PASSWORD` to the original password, with no percent-encoding, surrounding quotes or added newline. The worker constructs a SQLAlchemy URL object from the individual fields and passes the raw password to the driver. Use the existing `CLOUD_DB_CA_CERT` secret and keep `verify-full`. [Supabase shared-pooler username format](https://supabase.com/docs/guides/database/connecting-to-postgres)

Run **Actions → Scheduled research → Run workflow** on the branch containing the fix. Choose **storage**, leave the reconciliation date blank, and leave **send_telegram** unchecked. Keep the schedule and Telegram enablement variables unset or false. In **Run read-only storage audit**, expect a `database_connectivity` success record followed by a JSON report with `dry_run: true`.

If the step fails, use the reported category and stage:

| Category | Check |
|---|---|
| `configuration_validation_failure` | Compare the environment variable names, port, and password length with the GitHub environment setup. |
| `dns_or_network_failure` | Compare the exact pooler hostname and port with the Connect panel. Check runner reachability. |
| `tls_verification_failure` | Check that the configured CA and exact hostname belong to the intended Supabase endpoint. |
| `authentication_failure` | Compare the pooler host and role suffix with the successful restricted-worker psql test. Check the raw password secret without printing it. |
| `insufficient_database_privileges` | Use the stage to distinguish schema reads from report functions. Compare the restricted role against `infrastructure/cloud/grants.sql` before proposing a targeted change. |
| `missing_table_or_schema_mismatch` / `migration_mismatch` | Confirm the target database and that the deployed revision matches the checked-out workflow code. |
| `sql_query_failure` / `database_connection_failure` | Record the run number and the sanitized stage and category for diagnosis. |

The diagnostic runs in a read-only transaction, checks the migration head and probes observation SELECT access with zero returned rows. The detail code never prints a driver exception, SQL parameters, or a DSN.

## Separate Vercel FastAPI deployment

Use the [Phase 14A backend runbook](VERCEL_BACKEND_DEPLOYMENT.md) for the two-project Preview setup, the exact environment variable names, and the authentication acceptance checks.

## Supabase Cron dispatch

When native GitHub scheduling misses market ticks, an owner can register the same cadence in the existing Supabase project. The jobs dispatch the existing GitHub workflow. Its compute, role grants, database locks, and Telegram ownership gates still apply.

1. Sign in to the Supabase project used by the worker. Enable Cron and the `http` extension in the `extensions` schema. In Vault, create `tradepilot_github_actions_dispatch_token` with a fine-grained GitHub token scoped to `velmirai/tradepilot-ai` and **Actions: Read and write**. Keep the token in Vault and rotate it before expiry. [Supabase Cron](https://supabase.com/docs/guides/cron) · [GitHub dispatch permissions](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
2. Run [supabase-cron.sql](../infrastructure/cloud/supabase-cron.sql) in the owner SQL Editor. It registers six named jobs as inactive. Run a single watchdog dispatch from the SQL Editor and verify its run in GitHub Actions before enabling the jobs.

   ```sql
   DO $$
   DECLARE
       dispatch text;
   BEGIN
       SELECT command INTO STRICT dispatch
       FROM cron.job
       WHERE username = current_user AND jobname = 'tradepilot-cloud-watch-day';
       EXECUTE dispatch;
   END;
   $$;
   ```

3. Enable TradePilot's Supabase jobs after the dispatch succeeds. For the native GitHub schedule, turn off `CLOUD_SCHEDULE_ENABLED` and `CLOUD_MONITOR_ENABLED` once a Supabase tick reaches Actions. Keep `CLOUD_TELEGRAM_OWNER=cloud` and `CLOUD_TELEGRAM_ENABLED=true`.

   ```sql
   SELECT cron.alter_job(jobid, active := true)
   FROM cron.job
   WHERE username = current_user AND jobname LIKE 'tradepilot-cloud-%';
   ```

   ```bash
   gh variable set CLOUD_SCHEDULE_ENABLED --body false
   gh variable set CLOUD_MONITOR_ENABLED --body false
   ```

The requests use bounded HTTPS calls from Postgres, and the database reads the token from Vault only when making the call. Cron records SQL execution status in `cron.job_run_details`. GitHub lists these externally triggered executions as `workflow_dispatch`. Use the Cron start times and the matching GitHub runs to verify the cutover.
