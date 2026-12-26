# Phase 15B cloud research reliability

## November 27 incident

A regular 09:15–15:30 IST NSE session has 25 completed 15-minute boundaries across two
indices, or 50 index research slots. The previous sender planned 24 consolidated updates
because its routine projection stopped before the 15:30 boundary. Two updates were reported
received on November 27, 2026, which is 2/24 (8.3%) if the exchange calendar confirms a
regular session. The opening, closing, and report delays are user observations. A report
showing 50 available cycles cannot distinguish timely execution from reconciliation.

The code audit found independent causes of missing or late coverage:

- The sender only attempted to project one current boundary from transient agent state.
  Later recovery could finish previous research without ever creating those outbox rows.
  Pending routine updates expired at the next boundary and were lower priority than
  other research alerts. Opening projection also required the run to occur during the
  window and was limited during initial sender enrollment.
- The worker treated a persisted missing slot as final. Its fast path checked only the
  latest pair and could overlook earlier gaps. Prior-day analysis passed a current-day
  clock to the indicator engine, which selected the wrong date for the recovered candles.
- GitHub schedules can run late or be dropped, and a dispatch accepted by GitHub only
  proves enqueue. A short signal freshness cutoff intentionally rejects late candidates.
  GitHub's default concurrency group replaces a waiting job when another arrives. The
  running job continues, and the next run reconciles from the durable slots.
  Hard deadline or database failure aborts uncommitted work. Telegram rate limits are
  retryable; a timeout after sending may mean Telegram already delivered the message.
- The existing advisory lock and unique keys prevent duplicates. Ambiguous Telegram
  claims intentionally becoming terminal is a coverage trade-off, distinct from deduplication
  preventing an unsent boundary from being created. No production evidence identified a
  particular deadline, outbox failure, or dropped dispatch on November 27.

The available GitHub account received HTTP 404 when listing run metadata. No explicitly
authorized connection settings for the active database were available in this session.
To establish what actually happened, run the following from `apps/api` using the existing
least-privilege cloud worker connection configured for `verify-full`. The query opens a
read-only transaction, reports only metadata, and distinguishes an unverified calendar
from a verified no-session day.

```bash
python -m app.cloud.coverage --date 2026-11-27
gh run list --workflow scheduled-research.yml --created 2026-11-27 --limit 100 \
  --json number,event,createdAt,startedAt,conclusion
```

Compare the due and processed timestamps for both indices, outbox status and delivery
delay, and runner start times. Include earlier UTC dates in GitHub if investigating before
05:30 IST. If the new scheduler is present for a subsequent day, also compare the owner-only
`tradepilot_scheduler.dispatch_log` tick, HTTP status and returned GitHub run ID with the
workflow summary timestamp.
A NULL dispatch status is unconfirmed and a 2xx response is acceptance, not execution.
No token, endpoint response body, destination, or message body is required for the audit.

## Processing and delivery

- PostgreSQL serializes research with advisory transaction lock 870108 and Telegram with
  lock 382710. Durable slot identity is
  the IST candle start, index, and interval, unique per owner. Failed provider work rolls back
  its day savepoint. Work for the current session is attempted first. Historical catch-up
  examines at most two other days per dispatch within a six-day lookback, admits them only
  in the first 60 seconds, and the CLI retains its existing 110-second hard deadline.
- Missing records can be filled in place when verified candles arrive. Late first claims
  and previously marked missing slots are counted separately. Only a newly processed current
  candle with full verified coverage can qualify within the two-minute signal deadline.
  Paper and live execution are still blocked, including `unverified_depth`.
- The cloud sender projects one consolidated update per verified pair, including the final
  candle. A verified pair can still be reported when a missing earlier candle blocks strategy
  analysis. The opening and closing notice use exchange calendar times. Reports include
  on-time, late, recovered and missing slots, plus verified 15- and 45-minute index outcomes.
  Research coverage can still improve on the dashboard after a report has been sent once.
- A notice sent over five minutes after its scheduled time is visibly labelled delayed.
  Routine catch-up can send until 45 minutes after close. Opening, closing, and report
  notices remain deliverable until midnight IST. Older research can be reconciled without
  a backlog of notifications. Cloud signals expire at the existing
  two-minute freshness cutoff. The sender retries definite connection failures and Telegram
  rate limits. Ambiguous outcomes and interrupted in-flight sends are terminal to minimize
  duplicates because the Telegram send API has no workflow-owned idempotency key.
- The Agent dashboard shows successful execution separately from the heartbeat, the next
  expected boundary, and research and Telegram coverage for the current IST date. The
  coverage denominator includes due lifecycle and research updates after a five-minute
  grace period, or immediately once delivered. Signals and optional system alerts do not
  count toward this percentage.

## Recommended scheduler and resource budget

Use **Supabase Cron as the sole primary clock**, a conditional PostgreSQL watchdog in the
same database, and GitHub Actions as the bounded executor. The watchdog checks the
verified calendar, recent agent heartbeat and actionable outbox rows. It attempts at most
three recovery dispatches per IST day. Disabled jobs use a new name prefix, and the older
Cron jobs are not edited. Advisory locks and unique keys still protect the database if
the same job starts twice. Keep GitHub native schedules as a manual fallback path
with the native cron gates disabled after an approved cutover. Supabase and GitHub remain
shared dependencies, and an accepted dispatch still has no execution latency guarantee.

| Resource | Estimate for a 23-weekday month |
| --- | --- |
| Actions standard Linux jobs | Up to 29/day or 667 regular runs, plus 69 capped recoveries, for 736 runs. Verified holidays suppress later runs once the calendar is known. |
| Actions billed minutes | 1,334 regular or 1,472 with all recoveries at 2 billed minutes/job. The recovery scenario uses 2,208 at 3 minutes/job, above a 2,000-minute GitHub Free private-repo allowance. Confirm the allowance across the account and measure cold and warm job durations before activation. |
| PostgreSQL | Up to 1,150 index slots and 644 baseline notification rows per month. The full-session fixture used 0.42 MB (about 9.6 MB/month). Allow up to 22 MB/month from the 0.95 MB/session test bound including research, candle and evidence rows. The scheduler ledger keeps 45 days, roughly 1,440 rows at 32/day. Check the real baseline with the storage audit. Existing storage thresholds are 250 MB warning and 300 MB for limiting optional capture, below Supabase Free's 500 MB. |
| Upstox REST | The normal candle path uses up to 8 cached exchange-date lookups and 4 candle reads per runner. Budget roughly 8,000 ordinary or 8,900 including expected recovery runs at this rate. Multi-day catch-up, transient retries, initial instrument bootstrap and optional scanner/quote capture are additional. Keep the scanner off for the budget estimate. |
| Telegram | 28 baseline sends/session or up to 644/month, plus premarket health, qualifying signals, outcomes and retries. A worker attempts at most 8 sends in its 25-second delivery budget. |

Reference limits and scheduling behavior are documented by the providers. [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) · [GitHub schedules](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows) · [GitHub concurrency](https://docs.github.com/en/actions/concepts/workflows-and-actions/concurrency) · [Supabase Free limits](https://supabase.com/pricing) · [Supabase Cron](https://supabase.com/docs/guides/cron) · [Upstox rate limits](https://upstox.com/developer/api-documentation/rate-limiting/)

## Staging rollout after approval

1. Use a clean worker branch with Phase 15A applied, reviewed for GitHub environment access
   and excluded from Vercel deployment. Preserve the active branch, database and scheduler.
   Confirm the role, origin, CA, analytics token, running Agent and stale-signal rules from
   the Phase 15A guide. Dispatch `storage`, then `research` with `send_telegram=false`.
   Set `WORKER_REF` to the approved staging branch.

   ```bash
   gh workflow run scheduled-research.yml --ref "$WORKER_REF" -f operation=storage
   gh workflow run scheduled-research.yml --ref "$WORKER_REF" -f operation=research -f send_telegram=false
   ```

2. On the disposable staging database, repeat a current boundary and an audited past day.
   Confirm stable slot IDs, 50 index slots for a regular session, close/report timing, and
   no late signal. For a delivery smoke test, use an approved dedicated staging chat and
   isolated outbox destination. Never start two owners of the same destination.
3. Keep both scheduler gates disabled for staging. Only after approval, use the Supabase
   owner to install [supabase-cron.sql](../infrastructure/cloud/supabase-cron.sql) in staging.
   Set its `dispatch_ref` to the approved staging worker branch before running it. Store a
   repository-scoped GitHub Actions dispatch credential in Vault and verify that all six
   `tradepilot-reliability-*` jobs are inactive after installation. There is no app migration.
4. After separate activation approval and runtime budget verification, disable the old primary
   clock for the target and enable only the new job set as one cutover. Compare accepted cron
   ticks with GitHub workflow starts and verify the midday and close coverage. For rollback,
   deactivate the new jobs and restore the previously approved trigger. Use the manual audit
   to investigate coverage without replaying Telegram.

Weekends are skipped by the normal clock, and holidays are based on the verified exchange
calendar. An announced weekend or out-of-hours special session requires an approved manual
dispatch or an explicit schedule adjustment.
