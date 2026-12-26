# Phase 11B implementation and isolated verification

The implementation is in the local working tree. No code was pushed, no hosted schedule or public API was activated, and the live PostgreSQL schema, records, local Docker deployment and Telegram sender were left in place.

## Delivered

- Local and scheduled-cloud runtime modes, verified TLS, ephemeral application connections, and a shared PostgreSQL login limiter. Cloud authentication is disabled by default.
- A one-shot research CLI, transaction-scoped advisory lock and unique durable claims, both NIFTY and BANK NIFTY, exact completed-candle validation, immutable decision inputs, approved ML inference, and bounded historical reconciliation. Only the latest eligible slot within two minutes can emit a research candidate.
- Bounded Telegram projection and delivery, delivery lease and retry handling, opening and closing events, completed-candle outcomes, and expected-slot health. The local worker keeps interactive commands.
- Observation write policy, usage thresholds, dry-run retention, least-privilege staging grants, guarded workflow, Vercel entrypoint, and filtered transfer and verification tooling.

## Source transfer and financial reconciliation

The read-only source export is in the private local directory `/tmp/tradepilot-phase11b-export.5eJZX7/filtered`. It contains a PostgreSQL archive, a filtered observations COPY file, and a checksum manifest. This is a sensitive, temporary artifact. The restore matched row counts and SHA-256 digests across 38 public tables, had zero stream rows and retained 11,277 other observations. Staging PostgreSQL reported 20,469,427 bytes before the cloud migration. The retained account balance was ₹10,000.00, with zero paper orders and fills in the source snapshot. Per-table checksums also covered instrument IDs, paper risk and ledger state, history, ML artifacts, Telegram and audit records.

Only the disposable copy was upgraded to revision `0009_scheduled_cloud`. The staged API readiness and auth gates passed. PostgreSQL reported that the worker and API roles could not insert paper orders or fills. Existing regression tests cover the local execution-depth gate and paper-account controls.

## Test results

The full API suite passed 122 tests, including 13 new scheduled-cloud tests. The frontend suite passed six browser flows and the separate frontend proxy authentication flow through an isolated API and disposable account. Frontend typecheck and lint passed. The API suite emitted an existing Starlette warning about the `httpx` test client. Ruff passed on the changed API files. The actual one-shot CLI against the disposable restore failed closed with `token_missing`, zero processed slots and no Telegram send.

## Performance and capacity

A synthetic session processed all 25 candle boundaries for both indices, against isolated PostgreSQL, with five prior simulated sessions of candle warm-up. It allocated 442,368 bytes and took 0.084 seconds median and 0.156 seconds maximum per two-index cycle in that run. These figures exclude hosted runner setup, dependency installation, Upstox and Telegram round trips, and approved-model execution. The 30/90/180/365-day estimates are 32/46/66/109 MB base and 44/81/137/253 MB higher-use. See [Cloud storage policy](CLOUD_STORAGE_POLICY.md) for assumptions.

Actual GitHub-hosted billed time remains unmeasured because pushing code and activating hosted runs require owner approval. Cap the schedule only after verifying that the billed program stays below 1,500 minutes per month and within the included compute allowance. At up to 621 invocations in a 23-weekday month, two billed minutes per run projects to 1,242 and three projects to 1,863, excluding additional runs. The workflow reports worker-step wall time. Use GitHub's billed execution-time report for the cutover decision.

## Files changed in Phase 11B

This list covers edits made in Phase 11B, including files that already contained user changes. It excludes unrelated changes present when the phase began.

| Area | Files |
|---|---|
| Runtime and storage | `apps/api/app/config.py`, `apps/api/app/main.py`, `apps/api/app/core/cache.py`, `apps/api/app/core/database.py`, `apps/api/app/services/health.py`, `apps/api/app/market_data/service.py`, `apps/api/app/market_data/storage.py`, `apps/api/app/models/__init__.py` |
| Research and Telegram | `apps/api/app/agent/service.py`, `apps/api/app/ml/inference.py`, `apps/api/app/cloud/__init__.py`, `apps/api/app/cloud/evidence.py`, `apps/api/app/cloud/research.py`, `apps/api/app/cloud/storage.py`, `apps/api/app/cloud/telegram.py`, `apps/api/app/telegram/messages.py`, `apps/api/app/telegram/outbox.py`, `apps/api/app/telegram/worker.py` |
| API and UI | `apps/api/app/api/v1/accounts.py`, `apps/api/app/api/v1/agent.py`, `apps/api/app/api/v1/analyst.py`, `apps/api/app/api/v1/health.py`, `apps/api/app/api/v1/paper.py`, `apps/web/src/features/agent/AgentCenter.tsx`, `apps/web/src/lib/agent-contracts.ts` |
| Infrastructure | `.gitignore`, `.env.cloud.example`, `.github/workflows/scheduled-research.yml`, `apps/api/alembic/versions/0009_scheduled_cloud.py`, `apps/api/pyproject.toml`, `apps/api/vercel_app.py`, `apps/api/vercel.json`, `infrastructure/cloud/grants.sql`, `infrastructure/cloud/transfer.py` |
| Tests and docs | `apps/api/tests/test_scheduled_cloud.py`, `apps/api/tests/test_phase2.py`, `docs/SERVERLESS_DEPLOYMENT.md`, `docs/CLOUD_STORAGE_POLICY.md`, `docs/CLOUD_RECOVERY.md`, `docs/PHASE11B_REPORT.md` |

## Owner gates

Follow the exact sequence in [Serverless deployment](SERVERLESS_DEPLOYMENT.md). Hosted TLS and pooler verification, a protected Vercel preview build, real Upstox and Telegram tests from Actions, and actual Actions billing samples remain pending. Keep the cloud workflow schedule, Telegram delivery, and cloud API disabled until the corresponding approvals and acceptance checks pass.
