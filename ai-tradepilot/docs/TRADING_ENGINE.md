# Paper trading engine

FastAPI owns manual, synchronous paper market orders. PostgreSQL serializes account mutations with a row lock and commits the order, fill, position, cash, ledger, daily statistics, and audit event together. One unique request key per account returns the original result on retry. Reusing the key with a different intent returns a conflict. A partial unique index permits one open position per account. Orders finish as filled or rejected in the same request. There is no queued entry workflow and reserved buying power is zero.

Entry fills use the displayed ask rounded up to the exchange tick plus configured adverse ticks. Exits use the displayed bid rounded down minus adverse ticks. Orders use whole exchange lots and fill in full only. Displayed size, when supplied, must cover the order. Without size, simulation can verify price but cannot verify how much liquidity would have been available. Estimated charges combine a flat brokerage amount and configurable statutory and transaction basis points. They are not a broker tariff. Prices and account calculations use Decimal and PostgreSQL NUMERIC. Ledger updates reconcile to cash.

The startup-supervised paper monitor polls open positions every two seconds. Its account lock is shared with manual closes and other workers. It marks at the latest verified bid, triggers stops and targets from that bid, and starts the end-of-session exit five minutes before the provider's derivatives session ends. Missing executable data leaves the position open, records a critical event, and persists exit intent. A later verified quote can complete the exit at the current executable price. There is no fabricated fill or expiry settlement. A session outage can leave exposure unresolved beyond the close.

## Execution data availability

The Upstox REST quote `timestamp` describes response generation. `last_trade_time` timestamps the last trade. V3 feed `currentTs` describes receipt of the tick. The reviewed interfaces do not establish an exchange observation time for each instrument's executable bid and ask. Chain receipt time has the same limitation. The production execution adapter therefore rejects unverified depth. Neither index LTPC nor an option's last traded price can substitute for executable prices. The fixture adapter used by tests supplies a per-instrument depth timestamp and cannot be selected from production configuration.

[Upstox Full Market Quotes V3](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/) · [Upstox Market Data Feed V3](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/)

## Phase 4.1 execution-depth verification

Run this read-only diagnostic from the repository root with the API environment configured for Upstox. It selects the nearest-expiry, closest-strike call for each index from the instrument master and checks that each REST quote matches the selected instrument token. It then opens two separately authorized V3 `full` subscriptions, each with a five-second observation window. Run during the NSE derivatives session to inspect in-session behavior. An after-hours run is useful for detecting replayed snapshots.

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml exec -T api python -m app.check_execution_depth
```

The diagnostic checks positive, finite bid and ask prices, an uncrossed book, positive displayed quantities, and prices on the contract tick grid. It reports midpoint spread in basis points and whether both sides display at least one exchange lot. Prices delivered as binary doubles receive a small grid-check tolerance for representation residue. The instrument master returned raw tick size `5` for both contracts. NSE specifies a ₹0.05 tick for these index options, so the Upstox adapter now converts this instrument-master field from paise to INR for the supported index options. Previous catalog rows refresh on the next provider synchronization.

### Why the execution gate stays closed

| Source | What the timestamp describes |
| --- | --- |
| REST V3 `data.timestamp` | REST response generation. The per-instrument depth arrays supply prices, quantities, and order counts without an exchange depth timestamp. |
| WebSocket V3 `FeedResponse.currentTs` | Frame-level tick receipt. The same timestamp applies to the envelope containing the instrument map. |
| LTPC `ltt` and REST `last_trade_time` | A trade occurrence. Book changes can occur independently of trades. |
| WebSocket ping, market status, and backend receipt time | Socket liveness, segment status, and local arrival respectively. |

The official protobuf places `currentTs` at field 3 of `FeedResponse`. The `feeds` map is field 2. The fields in `Quote`, used by `marketLevel.bidAskQuote` and `firstDepth`, are bid quantity, bid price, ask quantity, and ask price. There is no depth-level observation time or per-book sequence to detect missing depth updates across disconnects. The docs describe startup status and snapshot messages followed by live updates. A changed instrument book in a subsequent frame establishes that Upstox delivered a changed observation. It supplies no bound on when the exchange observed that book. The diagnostic labels the first observed book separately on each connection and never supplies records to the execution adapter.

### Observed results

Upstox reported NFO closed on November 24, 2026 at 22:19 IST. REST and both WebSocket connections returned the following same book values.

| Contract | Bid × displayed units | Ask × displayed units | Lot | Tick | Spread |
| --- | ---: | ---: | ---: | ---: | ---: |
| NIFTY 25350 CE 01 DEC 26 (`NSE_FO\|47804`) | ₹268.95 × 650 | ₹270.95 × 65 | 65 | ₹0.05 | 74.09 bps |
| BANKNIFTY 62600 CE 29 DEC 26 (`NSE_FO\|59929`) | ₹1,555.40 × 30 | ₹1,585.00 × 120 | 30 | ₹0.05 | 188.51 bps |

The REST response timestamps were 22:19:27 IST. WebSocket snapshots had fresh envelope timestamps around 22:19:28 and 22:19:33 IST on successive connections, with the same books and last-trade times from November 23 around 15:39 IST. This demonstrates that fresh response and envelope timestamps can accompany unchanged after-hours snapshots. No open-session depth, live eligible preview, or live paper fill was verified. The existing simulator tests independently cover eligible preview, fills, charges, cash reconciliation, and net P&L with synthetic test fixtures through an isolated execution adapter.

### Read-only paths to evaluate

1. Ask Upstox for a supported per-instrument depth timestamp or written guarantees for instrument-level book freshness, replay, sequence gaps, and reconnect behavior. Recheck both contracts during the derivatives session if such a guarantee becomes available.
2. Consider licensed NSE Data & Analytics F&O Level 2 directly or through an NSE-authorized distributor. The official normal-market contract depth message describes an instrument-specific timestamp alongside buy and sell levels. Verify the timestamp semantics, sequence recovery, entitlements, and permission for simulated execution before adopting it. A vendor must preserve those fields end to end.

There is no verified free substitute in this assessment. No subscription, Redis execution cache, or production depth stream was added. Caching an unverified book would preserve the ambiguity. A future adapter must clear eligibility across connection generations and require a newly verified executable book before resuming.

[Upstox V3 WebSocket documentation](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) · [Official protobuf](https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto) · [Full Market Quotes V3](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/) · [NSE contract specifications](https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications) · [NSE F&O Level 1 and 2 feed specification](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Real%20time-FO-L1L2-V1.7.pdf) · [NSE real-time data subscription](https://www.nseindia.com/static/market-data/real-time-data-subscription)
