# Phase 11C deployment readiness report

## Implementation

- The scheduled workflow requires the environment secret `CLOUD_DB_CA_CERT` as a single CA certificate PEM. The preflight checks for the pooler host, port, database, login and a password with at least 20 characters. It rejects a missing, malformed or expired certificate, a non-CA certificate, and any SSL mode other than `verify-full`. It reports configuration names only.
- The preflight uses a mode-`0600` file under `RUNNER_TEMP` and exports its path as `TRADEPILOT_POSTGRES_SSLROOTCERT`. It cleans up a failed preflight immediately and removes a successful preflight's file in an always-run cleanup step.
- Scheduled jobs require the repository variable `CLOUD_SCHEDULE_ENABLED=true`. Manual storage dispatch reaches only the read-only storage CLI, with Telegram disabled and no Telegram or Upstox credentials in that step. The worker retains `contents: read`, checkout with persisted credentials disabled, workflow concurrency control, and a four-minute job timeout.
- Updated ignore rules cover private environment files, credential locations, certificates, keys and backup formats. Keep encrypted exports outside the repository even when using an ignored filename.

## Credential audit

Gitleaks found zero matches in the tracked working files, nonignored untracked working files and all locally available refs and reflogs across three commits. An exact-value comparison for credential assignments in the local private environment files found no matches in those worktree files or Git snapshots. This audit covers the local clone. It cannot establish the contents of remote-only history, deleted remote refs, hosted logs or external backups.

The actual private `.env`, `.env.save` and `.env.save.1` are ignored and absent from the index. The sample `.env.example` is tracked by design. One tracked editor artifact matched the new ignore pattern and had no credential match:

| Filename | Commit ID |
|---|---|
| `nano.51424.save` | `25508bc54338fc9864371767320b22f75a26d76e` |

The candidate in `apps/web/package-lock.json` is consistent with npm Subresource Integrity metadata. All 438 integrity digests decoded to the expected lengths. No credential-shaped JSON fields, URL userinfo, or credential query keys were present in the current lockfile. The lockfile was kept intact.

## Tests and runner usage

- Four preflight tests passed, covering explicit TLS mode, valid CRLF PEM, private file permissions, missing fields, malformed PEM, and the password boundary with no value disclosure.
- YAML and Bash validation, workflow guard checks and `git diff --check` passed.
- 26 scheduled-cloud, completed-candle and Telegram regressions passed in disposable PostgreSQL and Redis. The suite emitted one Starlette test-client deprecation warning.
- An offline local package-only build and install took 0.92 seconds on system Python 3.14. This excludes hosted setup, Python 3.12 dependency installation and downloads, database/provider requests, and GitHub billing. The workflow now prints install and worker wall time separately.
- A month with 23 weekdays can trigger up to 621 scheduled jobs. Two billed minutes per job projects to 1,242 minutes. Three projects to 1,863. Measure cold and warm hosted runs, round per the billing view, and include retries, other CI usage and the repository owner's included compute before enabling the schedule. [GitHub job billing](https://docs.github.com/en/actions/how-tos/monitor-workflows/view-job-execution-time) · [GitHub Actions usage](https://docs.github.com/en/actions/concepts/billing-and-usage)

## Owner actions

After approving a push, set the CA, worker username, and worker password in the `phase11b-staging` GitHub environment. Match the exact Supabase session pooler hostname and port from its Connect panel. Leave scheduling and Telegram disabled, then manually dispatch **storage** and confirm the read-only report over verified TLS. Next run a manual **research** dispatch with Telegram unchecked during the verified NSE session. Capture cold and warm billed durations before authorizing any scheduled or Telegram activation. [Exact deployment steps](SERVERLESS_DEPLOYMENT.md)

Actual Supabase verification and billed GitHub execution remain pending. All changes were made locally. The existing Docker deployment, Supabase database, and Telegram delivery were outside the test environment.
