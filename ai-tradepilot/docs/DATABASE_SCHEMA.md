# Database schema plan

PostgreSQL 17 is the source of record. Use UUID primary keys, fixed-precision numeric columns for money and prices, integral quantity and lot fields, UTC timestamps with time zone, explicit foreign keys, and Alembic migrations. Record provider timestamps separately from received timestamps.

| Tables | Relationships and invariants |
| --- | --- |
| users, trading_accounts | One or more simulated accounts per authorized user. Account currency is INR and initial funding creates a cash ledger entry. Session storage is defined with auth. |
| instruments, market_candles, option_quotes | Instrument identity is unique by provider and provider key. Store exchange, expiry, strike, side, lot size, and effective dates. Candles are unique per instrument, interval, source, and opening time. Index quote reads by instrument and observation time. |
| market_regimes, strategies, strategy_experiments, backtest_runs | Link output to instrument, observation cutoff, strategy version, parameters, dataset and code versions. Index runs by strategy and completion time. |
| model_versions, signals | Record training provenance, features, calibration, and artifact references. Each signal links to its model or rule version and data cutoff. Support a no-trade outcome and rejected candidates. |
| orders, fills, positions, cash_ledger | Orders link to accounts, instruments, and optional signals. Enforce unique account-scoped idempotency keys. Fills have order references and unique simulation identifiers. Apply fills, ledger postings, and position changes in one transaction. |
| risk_events, equity_snapshots, trade_journal | Persist rule versions, decisions, input snapshots, and trade rationale. Index account history by event time. Store timestamped equity observations. |
| audit_logs, agent_runs, data_quality_events | Keep actor, correlation ID, event time, action or transition, and sanitized metadata. Record worker retry and dataset quality outcomes. |

Phase 2 introduces identity and the first account migration. Add domain tables when their owning phases start.
