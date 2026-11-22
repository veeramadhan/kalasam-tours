# API contracts

Phase 1 renders frontend fixtures. The following contracts will be implemented and published through FastAPI OpenAPI beginning in Phase 2.

| Endpoint family under /api/v1 | Purpose |
| --- | --- |
| /auth/session | Establish, inspect, or revoke an HTTP-only session. |
| /markets, /options | Query symbols, candles, instrument specifications, and option snapshots. Return source, observation time, freshness, and data availability. |
| /signals, /strategies | Read evidence, model version, no-trade reasons, and strategy metadata. Submit asynchronous backtests and fetch run results. |
| /paper-orders, /positions | Preview, submit, or cancel simulated orders and inspect the virtual account. Mutating requests use durable idempotency keys. |
| /performance, /journal | Query equity, P&L, cost attribution and trade rationale. Paginate results and export authorized records. |
| /risk, /agent | Read or update preferences and agent state. Audit configuration changes, start, stop, and kill actions. |
| /analyst | Answer research queries with available source IDs, timestamps, and uncertainty. |

Use ISO 8601 UTC timestamps, decimal strings for prices and cash, and stable error codes with correlation IDs. Represent an unavailable measurement with a null value and reason. Return asynchronous job IDs and statuses. Use explicit authorization and CSRF protection for cookie-authenticated writes. The WebSocket authenticates before subscribing and marks stale or disconnected feeds.
