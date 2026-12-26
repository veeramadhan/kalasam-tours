# Phase 14B.1 NSE Stock Scanner

## Repository audit and architecture

| Layer | Existing code reused | Scanner changes |
|---|---|---|
| Instruments and price data | [Upstox transport](../apps/api/app/brokers/upstox/client.py) already handles retries, Retry-After, request caching and broker authentication. The [provider](../apps/api/app/brokers/upstox/provider.py) intentionally exposes an index and options catalog to the trading paths. | [Universe selection](../apps/api/app/scanner/universe.py) intersects official NSE index lists by ISIN with the Upstox BOD master and suspension list. Metadata is refreshed once per IST trading date per universe. Generic equity and custom universes use NSE equity-series instruments with available NIFTY 500 industry labels. |
| Completed bars and research | [Candle grids](../apps/api/app/market_data/candles.py) use exchange session windows. [Indicators](../apps/api/app/research/indicators.py) already calculate EMA, ATR, RSI, MACD, VWAP, and prior highs and lows. | [Scanner service](../apps/api/app/scanner/service.py) uses those grids with a PostgreSQL rolling cache and a separate advisory lock. [Analysis and ranking](../apps/api/app/scanner/analysis.py) add same-time relative volume, matched 60-minute benchmark strength, industry momentum, spread and turnover checks, breakout evidence and research levels. |
| Cloud and persistence | [ScheduledResearch](../apps/api/app/cloud/research.py) and the GitHub workflow are the normal index entry point. PostgreSQL [AgentRecord](../apps/api/app/models/__init__.py) provides unique per-owner research keys. | The stock scan runs after successful index research with its own request budget. Configuration, rolling bars, snapshots, signals and closing reports use existing PostgreSQL permissions and uniqueness constraints. No migration is required. The same dispatch works with Supabase Cron. |
| Telegram | The existing [outbox](../apps/api/app/telegram/outbox.py) provides destination ownership, event deduplication, expiry, size limits and send recovery. | Each slot queues at most one stock summary with up to five candidates on either side. New high-score signals and stop invalidations are included in the summary. Active signals suppress repeats until expiry. Outright scanner failures are limited to one alert per hour. Existing index messages have priority. |
| Access and execution | FastAPI authentication and CSRF checks are already in place. [Paper execution](../apps/api/app/paper/engine.py) requires verified depth. | The [scanner API](../apps/api/app/api/v1/scanner.py) exposes owner-scoped reads and a CSRF-protected configuration write. The [Stock Scanner](../apps/web/src/features/scanner/StockScanner.tsx) shows status, coverage, rankings, industry heatmap, evidence, signal history and watchlists. Scanner signals are research records. The scanner has no order path and requires no model inference. |

The implementation sequence was instrument discovery and deterministic analysis, PostgreSQL and outbox integration, authenticated dashboard, then fixture benchmarks and rollout checks. The runner warms up against at least 200 completed, contiguous 15-minute trading slots, then requests current-session candles and fills missing observations. Signals require recent timestamped bid and ask fields as a liquidity input for research scoring. These fields carry no paper execution authorization. Candidate scores sum explicit components and are uncalibrated. Industry momentum is the median matched-window return of at least two covered members and represents the scanned sample.

Primary public constituent probes on 27 Nov 2026 returned 50, 100, 200 and 501 rows from the official NSE archive. NSE Indices' direct downloads timed out in this environment. The worker tries the verified archive first. Both Upstox public instrument files responded. Joining the actual snapshots resolved 50, 100, 200 and 494 eligible equities respectively, out of 2,403 eligible regular-series equities in the master. A suspension in another NSE series can share the same Upstox instrument key, so only regular equity-series suspension rows exclude a regular-series listing. See the [NSE Indices methodology](https://www.niftyindices.com/resources/index-methodology) and [Upstox instrument files](https://upstox.com/developer/api-documentation/instruments/).

## Measurement and limits

Upstox documents standard API caps of 50 requests per second, 500 per minute, and 2,000 per 30 minutes. Full V3 quotes accept up to 500 keys. The scanner defaults to eight calls per second, six workers, quote chunks of 100 and at most 50 equities. The warm path typically needs one intraday request per stock, one for the benchmark, and quote batches. A cold path adds historical calls plus calendar and catalog requests. [Upstox rate limits](https://upstox.com/developer/api-documentation/rate-limiting/) · [Full V3 quote contract](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/)

Estimate network pacing at roughly 7, 13, 26 and 63 seconds for 50, 100, 200 and 500 warm scans respectively, before network latency, retries, database and setup. The scanner receives at most 32 seconds of its worker's wall-clock budget. The higher quotas require separate hosted timing and resource validation, particularly 200 and 500 symbols. The all-equity universe can be resolved dynamically, but the worker ceiling blocks an all-market run above 500 symbols. Optional scanner writes stop at the existing database storage threshold.

Fixture results with disposable PostgreSQL and mocked Upstox responses:

| Stocks | Cold scan | Warm scan | Warm candle and quote calls | Rolling candle payload | Peak test-process RSS |
|---:|---:|---:|---:|---:|---:|
| 50 | 1.06 s | 0.94 s | 52 | 227 KiB | 302 MiB |
| 100 | 1.90 s | 1.88 s | 102 | 450 KiB | 326 MiB |
| 200 | 3.56 s | 3.41 s | 203 | 895 KiB | 360 MiB |
| 500 | 8.90 s | 8.43 s | 506 | 2,232 KiB | 547 MiB |

Peak RSS is cumulative for the test process. Payload sizes use PostgreSQL's reported JSONB storage and exclude indexes, WAL and table overhead. Synthetic indicator evidence compresses well, so the measured size is lower than a realistic production sizing target. At an estimated 0.5–1 KiB of uncompressed snapshot data per symbol and 575 slots per 23-session month, a 50-stock pilot would generate about 14–28 MiB of snapshot data before compression, signal history and database overhead.

Run the PostgreSQL fixture benchmarks and browser integration from the repository root:

```bash
cd apps/api
pytest -q -s tests/test_scanner.py
```

```bash
SCANNER_SCREENSHOT_DIR=/tmp/tradepilot-scanner-screenshots \
  node --test apps/web/tests/scanner-flow.test.mjs
```

The backend suite requires the repository's disposable test PostgreSQL and Redis configuration. Fixture measurements exercise analysis, database insert and reload, and API call counts with broker latency and request pacing disabled. Billed GitHub runner minutes require a hosted run with the scanner enabled. Record complete job durations and GitHub billing over several warm cycles, a cold cycle, and close before setting a production flag.

## Deployment and validation

1. Deploy the scanner API and frontend to the protected preview. Keep the existing Phase 14 API role and TLS settings. Open **Stock Scanner** and leave the universe on NIFTY 50.
2. Publish the worker changes to a staging branch with the established GitHub Actions environment. Keep the production feature flag unset and manually dispatch the staging branch during a verified NSE session after the first completed candle:

   ```bash
   gh workflow run scheduled-research.yml --ref <staging-branch> \
     -f operation=research -f scan_stocks=true -f send_telegram=false
   ```

3. Inspect the worker JSON for scanner status, coverage, Upstox attempts and rate limits, elapsed seconds and peak RSS. Compare the scan timestamp and coverage with the protected dashboard. Repeat the same slot to verify idempotency and a subsequent slot to verify cache reuse. Validate quote depth and candle completeness with the real Upstox account.
4. Verify one consolidated message in the approved test chat and one closing report. The closing report is eligible five minutes after the verified session closes. Set `CLOUD_STOCK_SCANNER_ENABLED=true` only once the pilot passes. Keep `CLOUD_STOCK_SCANNER_MAX_SYMBOLS=50`, `CLOUD_STOCK_SCANNER_CONCURRENCY=6`, and `CLOUD_STOCK_SCANNER_RPS=8` during the pilot. Existing Telegram ownership and delivery flags still apply.
5. Verify coverage, latency, missing-candle recovery, disk growth and Actions billing before increasing production scope. Leave Phase 14C activation pending until the scanner pilot is accepted.
