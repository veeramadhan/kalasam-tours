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

Phase 1 has shipped to the local codebase. Next.js production build, ESLint, strict TypeScript, and browser route and responsive checks passed. The market, strategy, execution, performance and analyst pages use labeled fixtures or availability states. Phase 2 begins after approval with service, persistence, authentication, and API integration.
