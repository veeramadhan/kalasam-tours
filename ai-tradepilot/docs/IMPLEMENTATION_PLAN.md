# Implementation plan

| Phase | Deliverable and verification |
| --- | --- |
| 1 | Migrate the approved HTML, ship ten routes and shared layout, preserve offline controls, and check direct loading, interactions, responsive layout, lint, types, and production build. |
| 2 | Create FastAPI, versioned API, PostgreSQL models and migrations, Redis, session authentication, environment settings, and Compose. Verify auth, CSRF, and database integration. |
| 3 | Integrate Upstox read-only market data and an offline provider. Verify instrument synchronization, freshness, rate limits, and reconnect behavior. |
| 4 | Implement risk policy, account ledger, paper fills, order cancellation, and kill switch. Verify deterministic rules and duplicate-safe submissions. |
| 5 | Inventory historical data and build cost-aware chronological backtesting. Test metrics, gap handling, and look-ahead prevention. |
| 6 | Add versioned rule and ML inference, model evaluation, calibration, and strategy selection. Verify reproducibility and out-of-sample performance reporting. |
| 7 | Integrate the evidence-grounded Ollama analyst and verify missing-data behavior. |
| 8 | Schedule the agent with Celery, add durable audit trails, monitoring, and end-to-end reliability validation. |

Each phase runs its relevant tests, lint and type checks, documents the result, and waits for approval before the next phase.

## Completion status

Phase 1 migrated the ten workspaces and responsive layout. Phase 2 added FastAPI, PostgreSQL 17, Alembic, Redis, private session authentication, and the authenticated paper account summary. Market, strategy, trading, performance, and analyst screens continue to show labeled fixtures or availability states.

Phase 2 verification covers backend integration against PostgreSQL and Redis, upgrade to `0001_initial`, Alembic schema drift, frontend lint and strict types, a production build, and a frontend-to-backend authentication test. Headless Chrome exercised login, logout, the account summary, all ten routes, and the responsive layouts. The Compose API, PostgreSQL, and Redis services reported healthy.

Phase 3 is implemented. Phase 4 is pending approval.

### Phase 2 verification follow-up

Verified the private account setup command on a fresh database. A second setup was rejected, and PostgreSQL showed one user and one account with ₹10,000.00 in both initial capital and cash. Chrome verified direct access and sidebar navigation to all ten authenticated routes. Dependency verification updated Next.js to 16.4.6, Zod to 4.6.7, and the API container's pip to 26.3.


### Phase 3 verification

The read-only Upstox adapter, offline provider, authenticated market routes, and market pages are implemented. PostgreSQL upgraded from `0001_initial` to `0002_market_data` with an existing Phase 2 user and paper account intact. The official public NSE master supplied 3,583 supported instrument records. Two synchronization runs preserved the same instrument IDs.

The backend suite passed 23 tests, including the existing authentication suite and tests for expiry and permission failures, malformed or missing observations, rate-limit recovery, quote freshness, reconnect and deduplication, and explicit offline mode. Frontend lint, strict types, the production build, the authentication integration test, and Chrome navigation across all ten routes passed. A synthetic backend-token canary was absent from the browser bundles.

The official quote and WebSocket authorization endpoints returned HTTP 401 when called without credentials. This environment had no Analytics Token, so live authenticated REST calls and WebSocket streaming remain to be verified with the backend probe in the README. Paper execution and Phase 4 remain pending.

## Phase 5 historical research

Strategy Lab uses persisted Upstox NIFTY and BANK NIFTY candles at 5m, 15m and 1h. The November 24, 2026 token audit returned 375, 125 and 35 candles per index for November 16–20, and 375 five-minute candles per index for January 3–7, 2022. Each index also returned five daily bars for January 3–7, 2000. Every sampled index series had zero positive-volume bars. These are sampled dates rather than a guarantee of continuous archive coverage. Upstox documents January 2022 intraday availability and January 2000 daily, weekly, and monthly availability. The 1–15 minute retrieval window is one month, longer minute intervals and hourly windows are a quarter, and daily requests may span a decade. The local research API supports the three existing intraday timeframes and fetches smaller windows. Upstox lists standard limits of 50 requests per second, 500 per minute, and 2,000 per 30 minutes per API and user. Research uses one worker and reuses the provider's rate-limit handling with bounded retry and saved progress.

The token returned HTTP 401 through Upstox's expired expiries, expired option contract, and expired premium candle endpoints. Upstox documents these endpoints as Plus features. Verified historical options premiums, lot sizes, and expiry metadata for expired contracts remain unavailable to this workspace. Current instrument-master metadata does not validate dated historical contracts. Options P&L is blocked, and index VWAP is ineligible because these index values have no genuine traded volume. [Historical Candle Data V3](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) · [Expired Instruments](https://upstox.com/developer/api-documentation/announcements/expired-instruments-api/) · [Rate limits](https://upstox.com/developer/api-documentation/rate-limiting/)

### Modeling and evaluation

The five versioned rules cover EMA continuation, opening-range breakout, RSI and Bollinger mean reversion, previous-session breakout, and volume-backed VWAP recross. The common risk controls use an ATR stop, optional target, estimated fees and adverse slippage, no leverage, one open model position, and an IST trading-day loss budget. The engine applies the exchange session schedule before accepting candles and flags missing, malformed, or conflicting data. It excludes non-contiguous or incomplete sessions and resets feature warm-up at data gaps. Hourly candles include the provider's scheduled final partial hour.

Underlying-index research uses fractional reference units priced in INR to represent a cash-limited model of index movement. It does not model tradable index instruments, option prices, or executable historical depth. A completed bar can place an entry at the next eligible bar's open. The last session bar is reserved for exits. If both stop and target trigger inside the same candle, the stop takes priority. Stops gapped through fill at the adverse observed open, targets gapped through use the target, and session exits use the last known candle close. Gap fills can exceed planned losses. Actual fees, fill depth, and slippage may differ.

Runs use 60% training, 20% validation, and 20% final held-out by complete session count. Indicators can carry earlier chronological warm-up across these boundaries, but each period starts with separate flat capital. The engine reports anchored walk-forward slices inside the pre-holdout data, validation-only parameter/cost/slippage sensitivities, validation-only strategy comparisons, and causal EMA50 market regimes. It fits no parameters and evaluates the supplied base configuration on the holdout. Repeatedly changing rules after inspecting held-out results can overfit. Each run stores the request, engine version, input fingerprint, quality warnings, and simulated output. Sharpe and Sortino require at least 20 held-out daily return observations and suitable denominators.


The isolated live-provider smoke test used October 26 through November 20, 2026. It persisted 480 NIFTY 15m candles and 135 BANK NIFTY 1h candles. Each dataset had 20 complete sessions and six closed dates. The NIFTY EMA run produced zero held-out trades and the BANK NIFTY opening-range run produced four modeled held-out trades, each over four held-out sessions. Both results and CSV exports were read through the authenticated Next.js proxy. The disposable paper account was unchanged.
