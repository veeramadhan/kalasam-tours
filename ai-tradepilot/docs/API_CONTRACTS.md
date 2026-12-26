# API contracts

Phase 2 implements the following endpoints in FastAPI. Next.js proxies browser requests at the same paths to keep authentication same-origin.

| Method and path | Access and response |
| --- | --- |
| `GET /api/v1/health` | Public liveness. Returns `{"status":"ok"}`. |
| `GET /api/v1/health/ready` | Public local readiness. Checks the PostgreSQL schema revision and Redis ping. Returns status and per-service checks, with HTTP 503 when degraded. |
| `POST /api/v1/auth/login` | Accepts a JSON username and password from the configured frontend origin. Sets an HTTP-only session cookie. Returns username, expiration, and the session-bound CSRF token. Invalid credentials return 401. Redis throttling returns 429. |
| `GET /api/v1/auth/session` | Returns the active session view. An expired, revoked, or missing session returns 401. |
| `POST /api/v1/auth/logout` | Checks the frontend origin and `X-CSRF-Token`. Revokes the session, clears its cookie, and returns 204. A rejected origin or CSRF token returns 403. |
| `GET /api/v1/accounts/paper/summary` | Returns the signed-in user's paper account mode, currency, initial capital, and cash balance. Money is encoded as a decimal string such as `"10000.00"`. |

API responses use `Cache-Control: no-store`. Error responses from API handlers contain `error.code`, `error.message`, and `error.request_id`. The request ID also appears in the `X-Request-ID` header. Validation responses omit supplied values. Production requires an HTTPS frontend origin and uses a Secure, host-only cookie with the `__Host-` prefix. Development uses a loopback origin. Both use SameSite=Strict. Sessions last eight hours by default.

## WebSocket authentication design

When streaming is added, terminate WebSockets at the same private frontend origin. Verify the exact `Origin` and the HTTP-only cookie against the server-side session before accepting the connection. Authorize subscriptions against that user, revalidate session expiration and revocation during the connection, and close unauthorized sockets with code 1008. Keep session credentials out of URLs and message payloads. Phase 2 exposes HTTP endpoints only.

The market and paper API routes are listed below. Strategy and analyst APIs remain outside these phases.

## Phase 3 market endpoints

All three routes require an existing TradePilot session. `index` is `nifty` or `bank-nifty`. Unsupported parameters return HTTP 422. Upstream data problems appear as sanitized codes in the response availability fields.

| Method and path | Response |
| --- | --- |
| `GET /api/v1/market/overview?index=nifty&interval=15m` | Provider source, session and stream state, nullable quote and freshness, and up to 200 completed candles from the merged historical and current-session intraday feeds. The response includes the latest observed and expected completion times and a candle freshness state. Intervals are `5m`, `15m`, and `1h`. Quote and candle failures are reported independently. |
| `GET /api/v1/market/instruments?index=nifty` | Provider instrument keys, symbols, expiry, strike, option side, lot size, tick size, and a sorted expiry list. |
| `GET /api/v1/market/options?index=nifty&expiry=YYYY-MM-DD` | Strike rows with nullable call and put legs. Each leg can carry provider prices, open interest, volume, Greeks, and a lot size validated against the instrument master. |

`candle_completed_at` is the verified session slot end for the last delivered bar. `candle_expected_at` is the most recent slot end that has passed. `candle_freshness` is `latest_completed` when those times match, `delayed` when an earlier bar is all that is available, `unavailable` when completion cannot be verified, or `demo` in offline mode. Older completed candles can accompany `candle_error`; consumers use the freshness field to decide whether to display current indicators.

Quote freshness uses the source trade timestamp. Option chain responses expose backend receipt time because the provider's chain body does not supply a per-leg exchange timestamp. Missing observations, timestamps, or Greeks remain absent or null. The `offline` source is synthetic and does not write market observations. [Full Market Quotes V3](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/) · [Historical Candle V3](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) · [Put/Call Option Chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/)

## Phase 4 paper endpoints

All routes require the private session. POST and PUT also require the configured Origin and session-bound `X-CSRF-Token`. All paths below are relative to `/api/v1`.

| Method and path | Response |
| --- | --- |
| `GET /accounts/paper/summary` | Cash, reserved buying power, marked position value, equity, realized and unrealized P&L, daily P&L, estimated charges, remaining risk, last mark, and entry capability. |
| `POST /paper/orders/preview` | Estimate for instrument key, quantity, stop, and optional target. Validation can return a 409 machine-readable rejection. |
| `POST /paper/orders` | Revalidated simulation using the same fields and a UUIDv4 `idempotency_key`. Returns a persisted filled or rejected order. |
| `GET /paper/orders` | Latest 100 orders with nullable fills. |
| `GET /paper/positions` | Open position, current verified mark, exit levels, and exit intent. |
| `POST /paper/positions/{position_id}/close` | Idempotent close using a UUIDv4 `idempotency_key`. A rejected close leaves the position open. |
| `GET /paper/trades`, `GET /paper/journal` | Latest 100 closed positions, prices, estimated charges, exit reasons, net P&L, and notes. |
| `PUT /paper/journal/{position_id}` | Saves notes on a closed trade. |
| `GET /paper/ledger` | Latest 100 immutable cash postings and resulting balances. |
| `GET /paper/risk`, `PUT /paper/risk` | Current limits and updates to configurable costs, spread, freshness, and slippage. |
| `GET /paper/risk/events` | Latest 100 risk, critical, and execution events. |
| `GET /paper/kill-switch`, `POST /paper/kill-switch` | Persistent state, timestamp, and reason. Changes require an explicit `active` boolean and reason. |
| `GET /paper/performance` | Realized and unrealized P&L, charges, win rate, average win and loss, drawdown, and recorded daily equity history. |

Money is returned as decimal strings. A recorded rejection includes a stable `rejection` code and a null fill. Resubmitting the same intent and key returns the recorded outcome. Use a new key after a completed rejection when making a new attempt. Conflicting key reuse returns HTTP 409. Restarting the API does not change ledger cash, the kill switch, or persisted exit intent.

## Phase 5 historical research

All paths below are relative to `/api/v1/research`. Reads require the private session. POST and PUT also require the configured Origin and session-bound CSRF token.

| Method and path | Response |
| --- | --- |
| `GET /coverage` | Coverage for `index`, `interval`, `start`, and `end`, with missing, duplicate, invalid, and conflicting candle counts by date. |
| `POST /sync` | Queue an incremental Upstox download for the supplied coverage window. |
| `GET /strategies`, `PUT /strategies/{slug}` | Rules, available data modes, saved ATR stop, optional target, opening-range bars, and RSI threshold. PUT saves account-scoped parameter defaults. |
| `POST /backtests` | Queue a versioned index research run with immutable input settings. Options mode returns `option_history_unavailable`. |
| `GET /jobs`, `GET /jobs/{id}` | List recent jobs or read a job's state, progress, original inputs and failure reason. |
| `POST /jobs/{id}/cancel` | Cancel a queued job or request cancellation at the next running checkpoint. |
| `GET /backtests/{id}/results` | Held-out metrics and daily/monthly returns, chronological evaluation, sensitivities, warnings, and input fingerprint. |
| `GET /backtests/{id}/trades`, `GET /backtests/{id}/equity` | Modeled held-out trades, or daily equity and drawdown. |
| `GET /backtests/{id}/comparison` | Compare the available strategies on validation data only. |
| `GET /backtests/{id}/export.csv` | Download held-out trades. |

A queue response has HTTP 202. A full queue returns HTTP 429 `research_queue_full`. Result requests for jobs without completed results return HTTP 409. Monetary results are decimal strings. Windows use completed Asia/Kolkata dates and are capped at 366 calendar days per job.

## Phase 6 ML research

Paths are relative to `/api/v1/ml`. All routes require authentication. All POST routes require the configured origin and the existing session-bound CSRF token.

| Method and path | Purpose |
| --- | --- |
| `GET /coverage` | Verified archive coverage for an index, interval and date window. |
| `GET /datasets`, `POST /datasets` | List prepared datasets or queue preparation and missing-history synchronization. |
| `POST /train` | Queue a bounded algorithm selection job for an owned dataset. |
| `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel` | Progress, status, logs and cancellation. |
| `GET /models`, `GET /models/{id}/evaluation` | Registry metadata and held-out evaluation. Artifacts are private to the backend. |
| `GET /comparison?dataset_id=...` | Model comparisons on a common dataset and chronological holdout. |
| `POST /models/{id}/approve`, `POST /models/{id}/deactivate` | Explicit research-only registry actions with a reason. |
| `GET /signal`, `POST /inference`, `GET /predictions` | Read-only current inference, an explicitly recorded research request, and prediction history. |

Signals have available, abstain, or unavailable states and omit probabilities when unavailable or abstaining. Absent approved models do not generate predictions. There is no ML route for trading.

## Phase 7 local analyst

Paths are relative to `/api/v1/analyst`. Every route requires the private session. POST and DELETE also require the configured Origin and session-bound CSRF token.

| Method and path | Purpose |
| --- | --- |
| `GET /health`, `GET /models` | Ollama connectivity and installed local model names. |
| `GET /conversations`, `POST /conversations` | List or create an owned conversation. |
| `GET /conversations/{id}/messages` | Saved messages and evidence citations. |
| `POST /conversations/{id}/chat` | Stream chat response events. |
| `DELETE /conversations/{id}` | Delete a conversation and its messages and snapshots. |
| `GET /context` | Grounded market-context preview for the selected index and interval, with optional expiry and draft evaluations. |
| `POST /reports`, `GET /reports/{id}` | Stream an on-demand structured report or retrieve a saved report. |
| `POST /generations/{id}/cancel` | Request cancellation of the owner's running generation. |

Chat and report outputs use `application/x-ndjson` with generation ID, context, progress, validated sections, and terminal status with `timing.generation_ms` and `timing.context_ms` on generated answers. The context identifies one grounded index and exposes candle freshness and completion times. The server packages only grounded evidence into sections. Unknown fact IDs, cross-topic IDs, and unstructured model prose trigger deterministic fallback. Reports can complete in fallback mode when Ollama is unavailable. A concurrent generation receives an `analysis_busy` stream error.

## Phase 8 research agent

All routes below are under `/api/v1/agent` and require the private session cookie.
Mutations also require the configured frontend Origin and a valid CSRF token.

| Method | Path | Response |
| --- | --- | --- |
| GET | `/status` | Persisted monitoring intent, worker heartbeat, and latest/expected candle completion and freshness for each monitored index during an open session |
| PUT | `/configuration` | Validated index, interval, strategy, scheduling and retention settings |
| POST | `/control/{start,pause,stop}` | Updated monitoring intent |
| GET | `/history/{job,activity,signal,notification,report}` | Scoped history with bounded `limit` and `offset` |
| POST | `/jobs/{id}/cancel` | Cancels a pending candle job or requests cancellation of the caller’s delegated history job. Completed jobs and repeats return HTTP 409. |
| POST | `/notifications/{id}/read` | Marks a notification read |
| GET | `/notifications/unread` | Unread count |
| GET | `/shadow` | Bounded research sample and subsequent index direction |
| GET | `/permission` | Fail-closed research execution summary |
| GET | `/health` | Database, Redis, feed, API process resources and available Upstox request counters |

Automatic history sync queues the latest verified trading date before today after a verified NSE close.
Job history follows persisted research-worker progress and terminal status.
Signal evidence and historical daily summaries also feed the existing scoped Ollama
context. The agent has no order submission route and never invokes paper execution.

## Phase 10 Telegram notifications

| Method and path | Response |
| --- | --- |
| `GET /api/v1/agent/telegram` | Session-authenticated integration health, delivery counts, upcoming verified update and recent sanitized delivery metadata. |
| `POST /api/v1/agent/telegram/test` | Session, health-independent enqueue with the existing CSRF and Origin checks. HTTP 202 means queued, 409 means disabled and 429 means test limit reached. |
