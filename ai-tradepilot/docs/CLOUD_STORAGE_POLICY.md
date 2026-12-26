# Cloud storage policy

Scheduled cloud stores completed 15-minute candles and the research records necessary to replay decisions. Dashboard and analyst requests fetch REST data without persisting quotes, option chains, or chart observations. Local ingestion and persistence stay unchanged.

Candle input bundles are immutable and content-addressed by SHA-256. A slot references the ordered candle bundles, receipt runs, calendar windows, strategy configuration, and the deployed revision. ML uses the existing approved 15-minute, three-bar-horizon inference path. Its result records the model ID and checksum, request, feature schema, and immutable historical input provenance when inference reaches that stage. A candle revision can update the latest observation while the original research input remains addressable. Verified full days are consolidated into the existing research history tables so the ML lookback can advance.

| Threshold | Behavior |
|---|---|
| 250 MB | Storage report marks `warning`. Review relation growth and projected annual usage. |
| 300 MB | Storage report marks `limit`. Optional scheduled quote capture is suppressed, and the report forbids large imports. Cloud API bulk research and ML writes are disabled throughout this rollout. |
| 350 MB | Operating budget. Review verified growth and recover/archive approved data before expanding workloads. |

Routine option-chain persistence and stream storage are always disabled in cloud. Optional per-slot REST quote evidence is off by default. It can be enabled with `TRADEPILOT_CLOUD_CAPTURE_QUOTE=true` for a controlled diagnostic run below 300 MB. Monitor Supabase database bytes and disk/WAL independently. [Database and disk sizing](https://supabase.com/docs/guides/platform/database-size)

## Dry-run retention

`python -m app.cloud.storage` reports candidate counts, tuple byte estimates, top table sizes and estimated dead rows in a read-only transaction. The 7-day diagnostics and 90-day candle windows are configurable with the CLI options. A candle candidate is marked as requiring dependency review. This audit output is not an eligibility list for deletion. Verify the legacy 1-hour Telegram endpoint fallback, pending outcomes and references. Retain all pinned inputs, their manifests, model artifacts, historical coverage, analyst grounding, Telegram delivery and deduplication evidence, and all financial/audit records. No expiry or deletion job is enabled.

## Forecast

The isolated filtered restore measured 20.47 MB. Use a 25 MB cloud planning baseline to allow for hosted overhead. The base and higher-use cases reserve 0.35 MB and 0.95 MB per trading day respectively. Both include index and evidence overhead, assume two indices and no full-chain capture, and take no credit for retention.

| Calendar days | Trading days assumed | Base MB | Higher-use MB |
|---:|---:|---:|---:|
| 30 | 20 | 32 | 44 |
| 90 | 59 | 46 | 81 |
| 180 | 118 | 66 | 137 |
| 365 | 240 | 109 | 253 |

Synthetic tests exercise a full session without an approved model or Telegram network traffic. Hosted growth will include model inputs, real candle revisions, outbox traffic, and actual usage. Re-measure after a representative week and compare against both scenarios.
