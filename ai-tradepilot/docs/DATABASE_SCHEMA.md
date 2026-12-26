# Database schema

Alembic revision `0001_initial` creates the Phase 2 schema on PostgreSQL 17. Models live in `apps/api/app/models/` and API schemas live in `apps/api/app/schemas/`. Rows use UUID identifiers and timezone-aware creation timestamps. Monetary amounts use `NUMERIC(18,2)`.

| Table | Relationships and constraints |
| --- | --- |
| `users` | Unique normalized username and Argon2id hash. A unique singleton column constrained to 1 enforces one owner at the database level. |
| `auth_sessions` | References the user with cascade deletion. Stores a unique SHA-256 token digest, indexed expiration, and optional revocation timestamp. |
| `trading_accounts` | A unique user reference enforces one account per owner. Mode is constrained to paper and currency to INR. Setup inserts ₹10,000 in initial capital and cash in the same transaction as the user. |
| `instruments` | Unique exchange and symbol, with positive lot and tick values when known. Instrument synchronization begins in Phase 3. |
| `strategies` | Unique slug and positive version, with an enabled flag that defaults to false. Strategy execution is deferred. |
| `audit_logs` | Records setup, login outcomes, and logout with a timestamp, optional user, and request ID. Indexed by user and action/time. |

Alembic is the schema change mechanism. Run `alembic upgrade head`, verify with `alembic current`, and check model drift with `alembic check`. Later phases add market candles and quotes, experiments and backtest runs, model versions and signals, paper orders and positions, cash ledger, performance snapshots, journal, risk events, and worker audit records.

## Phase 3 additive migration

Revision `0002_market_data` extends `instruments` with the provider key, underlying key, expiry, strike, option side, and synchronization time. It preserves the existing Phase 2 rows and columns. Live market observations are stored in `market_observations` with a foreign key to the instrument, observation kind, source, nullable provider observation time, receipt time, quality, and a normalized JSONB payload. A unique identity digest deduplicates retries. Candle revisions update a stored observation only when newer data changes the bar. Option chain timestamps are stored as receipt times, with the exchange observation time set to null.

## Phase 4

Revision `0003_paper_trading` extends the existing paper account without recreating it. It creates `paper_risk`, `paper_positions`, `paper_orders`, `paper_fills`, `paper_ledger`, `paper_days`, and `paper_events`. Closed positions store journal notes. Risk and execution events use one account-scoped event table. A partial unique index allows only one open position per account, order request keys are unique per account, and each order has at most one fill. Each fill has one cash posting. A database trigger denies UPDATE and DELETE on ledger rows.

The migration initializes risk defaults and records each existing account's current cash as its opening ledger balance. It does not change account cash or create another account. Initial setup for a new account writes the opening ledger row in the same transaction as the one-time ₹10,000 funding. Historical migration downgrade removes Phase 4 records and requires an explicit recovery plan and backup.

## Phase 5

`0004_historical_research` adds `historical_bars`, `research_sessions`, `history_coverage`, `research_strategy_configs`, `research_jobs`, `research_results`, `research_trades`, and `research_equity`. It seeds five version-one definitions in the existing `strategies` table with `enabled=false`. Users, paper account rows, execution state, and existing market observations are preserved.

Historical bars have a composite primary key over index, interval and timestamp. Session schedules are keyed by IST date and reused across symbols and intervals. Coverage stores quality and completeness per index, interval and date. Job records own isolated research trades, equity points and results. They reference the private user and versioned strategy without referencing paper orders, fills, positions, or ledger entries.

## Phase 6

`0005_ml_signal_research` adds `ml_datasets`, `ml_models`, `ml_evaluations`, `ml_predictions`, `ml_approval_audit`, and `ml_job_logs`. It reuses `research_jobs` and the historical archive. Artifacts are checksummed text in `ml_models`. Model versions are unique by training job and algorithm, and a partial unique index limits approval to one model per owner, index, interval and horizon. Recorded predictions deduplicate by model, candle and probability threshold. Existing users, bars, research results and paper records remain intact.

## Phase 7

`0006_local_market_analyst` adds `ai_conversations`, `ai_messages`, `ai_context_snapshots`, `ai_reports`, and `ai_generation_audit`. Records belong to the private owner. Conversation deletion cascades to its messages and snapshots. The generation audit retains the event status with a null link after conversation deletion. Existing paper, research and model tables retain their original data and permissions.
