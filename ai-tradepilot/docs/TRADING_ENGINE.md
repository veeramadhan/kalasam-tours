# Paper trading engine

FastAPI owns execution. MarketDataProvider supplies read-only data. PaperExecutionProvider consumes verified, timestamped observations and produces simulated fills with spread, slippage, costs, and adverse fills. Risk approval is a deterministic function of a candidate, market snapshot, account state, and versioned policy.

The agent progresses through idle, data collection, analysis, signal generation, contract selection, risk validation, paper submission, position monitoring, exit, and result recording. It may pause, enter error, be killed, or conclude no trade. Each run records its transition, input versions, and terminal reason.

A submission transaction acquires the account lock, checks the kill switch and current limits, and reserves capital. Use a unique idempotency key per account and order intent. Apply fills, position state, and cash postings atomically. Celery retries transient failures. Duplicate deliveries read the committed result. Exit processing applies gap and adverse execution assumptions.

Unit tests cover fill behavior, fees, expiry and settlement boundaries. Integration tests exercise idempotent retries, concurrent cash reservation, and kill-switch state transitions.
