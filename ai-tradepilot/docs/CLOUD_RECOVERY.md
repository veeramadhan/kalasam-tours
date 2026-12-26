# Cloud backup, filtered restore, and recovery

Keep the local database as the source of truth during all Phase 11B rehearsals. Use PostgreSQL client tools at least as new as the source server and Python with `psycopg` installed. Use a protected `PGPASSFILE` or libpq service configuration for credentials. Set `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, and TLS settings for the intended source or target independently. Establish identity before transferring with `psql -X -c 'SELECT current_database(), current_user'`.

## Backup and filtered transfer

1. Set the source connection and enforce read-only mode with `PGOPTIONS='-c default_transaction_read_only=on'`. Set `umask 077`. Save a full encrypted private backup. For a raw PostgreSQL archive, run `pg_dump --format=custom --schema=public --no-owner --no-acl --file=/private/path/tradepilot-full.dump`. Keep it outside the repository and GitHub artifacts. Validate it with `pg_restore --list` and a disposable restore.
2. Run `python infrastructure/cloud/transfer.py export /private/path/tradepilot-filtered` from the repository root. The destination directory must be new. A repeatable-read transaction snapshots the public schema and data. The tool exports all other observation kinds separately and produces counts and deterministic SHA-256 checksums per table. UUIDs are preserved.
3. Switch libpq configuration to an **empty approved staging database** and remove the source's read-only `PGOPTIONS`. Run:
   ```bash
   TRADEPILOT_CONFIRM_STAGING_RESTORE=empty-staging \
     python infrastructure/cloud/transfer.py restore-staging /private/path/tradepilot-filtered
   ```
   The tool refuses a nonempty public schema and verifies zero stream rows, the full table inventory, per-table row counts and checksums, and validated constraints after loading. An interrupted restore can leave staging partially loaded. Investigate it in isolation and use a new empty staging database for a retry.
4. Capture baseline size and reconcile paper account cash, initial capital, ledger, risk, open positions, orders and fills before applying the additive staging migration. Confirm the staged worker and API roles have no paper write privileges. Keep cloud authentication and Telegram sends disabled until their respective acceptance checks.

## Rollback

1. Disable the cloud schedule and sender and cancel outstanding cloud runs. Keep the backup and record the last committed candle and Telegram event keys. Preserve the database and evidence for diagnosis.
2. If the frontend was switched after a separately approved cutover, restore its previous local API routing. Reconcile cloud-only reports, decisions and outbox rows against the last local event key before sending again. Confirm only one sender owns the intended bot destination. Telegram can accept a send before PostgreSQL records it, so reconcile that ambiguity by event key before replay.
3. Do not overwrite a live ledger with an old backup. Restore to a fresh isolated database, verify checksums and risk/account totals, and recover the affected data only after review. Local services never need to stop for a filtered staging restore. If staging needs to roll back the code, disable the cloud worker and retain migration `0009` tables until their evidence has been exported and verified.
