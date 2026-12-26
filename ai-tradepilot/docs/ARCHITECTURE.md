# AI TradePilot architecture

The target is a modular monorepo. Phase 1 creates the web application and documentation. The remaining paths below describe where implementation will land as each phase begins.

```text
ai-tradepilot/
├── apps/
│   ├── web/
│   │   ├── public/{images,icons,fonts}/
│   │   ├── src/
│   │   │   ├── app/
│   │   │   │   ├── (auth)/login/page.tsx
│   │   │   │   ├── (platform)/
│   │   │   │   │   ├── layout.tsx
│   │   │   │   │   ├── dashboard/page.tsx
│   │   │   │   │   ├── market-intelligence/page.tsx
│   │   │   │   │   ├── ai-signals/page.tsx
│   │   │   │   │   ├── options-chain/page.tsx
│   │   │   │   │   ├── strategy-lab/page.tsx
│   │   │   │   │   ├── paper-trading/page.tsx
│   │   │   │   │   ├── performance/page.tsx
│   │   │   │   │   ├── trade-journal/page.tsx
│   │   │   │   │   ├── risk-settings/page.tsx
│   │   │   │   │   └── ai-analyst/page.tsx
│   │   │   │   └── layout.tsx, page.tsx, globals.css
│   │   │   ├── components/{ui,layout,charts,trading,ai}/
│   │   │   ├── features/{dashboard,markets,options,signals,strategies,
│   │   │   │             paper-trading,performance,journal,risk,ai-analyst}/
│   │   │   ├── hooks/
│   │   │   ├── lib/{api-client,websocket,utils}.ts
│   │   │   ├── stores/
│   │   │   └── types/
│   │   └── package.json, next.config.ts, tooling configuration
│   └── api/
│       ├── app/
│       │   ├── main.py, config.py
│       │   ├── api/
│       │   │   ├── dependencies.py
│       │   │   └── v1/{auth,markets,options,signals,strategies,paper_orders,
│       │   │           positions,performance,risk,agent,analyst}.py
│       │   ├── core/{security,database,exceptions,logging}.py
│       │   ├── models/
│       │   ├── schemas/
│       │   ├── repositories/
│       │   ├── services/
│       │   ├── brokers/
│       │   │   ├── base.py
│       │   │   ├── upstox/{client,instruments,historical,quotes,option_chain}.py
│       │   │   └── mock/
│       │   ├── market_data/{ingestion,validation,normalization,cache}.py
│       │   ├── intelligence/{candlesticks,market_structure,liquidity,indicators,
│       │   │                 volatility,options_greeks,market_regimes}.py
│       │   ├── strategies/{base,ema_vwap,breakout,trend_following,strategy_selector}.py
│       │   ├── ai/
│       │   │   ├── {features,training,inference,model_registry}/
│       │   │   └── llm/{ollama_client,prompts,analyst}.py
│       │   ├── backtesting/{engine,replay,metrics,walk_forward}.py
│       │   ├── trading/{agent,risk_engine,paper_broker,order_manager,
│       │   │             portfolio,cash_ledger,kill_switch}.py
│       │   ├── workers/{celery_app,market_tasks,analysis_tasks,trading_tasks}.py
│       │   └── websocket/{manager,events}.py
│       ├── alembic/
│       ├── tests/{unit,integration,backtesting,security}/
│       └── pyproject.toml, Dockerfile
├── infrastructure/{docker-compose.yml,postgres/,redis/,monitoring/}
├── scripts/{setup.sh,seed_demo.py,check_environment.sh}
├── docs/{ARCHITECTURE,DESIGN_MIGRATION,DATABASE_SCHEMA,API_CONTRACTS,
│         TRADING_ENGINE,RISK_MANAGEMENT,AI_RESEARCH,IMPLEMENTATION_PLAN,DEPLOYMENT}.md
├── reference/ai-tradepilot-premium-functional.html
└── .env.example, .gitignore, README.md
```

| Module | Responsibility |
| --- | --- |
| Web routes and platform shell | Next.js App Router handles presentation, navigation, UI state, and API consumption. Feature modules own page composition. Reusable UI, charts, and layout live in components. |
| FastAPI transport and services | Thin routers parse and authorize requests, invoke services, and return Pydantic schemas. Services coordinate domain logic and transactions. WebSocket events expose authorized views. |
| Persistence | SQLAlchemy models own persistence mappings. Repositories expose testable interfaces where substitution helps. Alembic versions every schema change. |
| Market data and intelligence | MarketDataProvider isolates read-only Upstox and offline fixtures. Ingestion validates timestamps and freshness, normalizes inputs, and caches quotes. Intelligence computes technical features on eligible observations. |
| Research | Backtesting replays observations chronologically and measures costs and drawdown. AI produces versioned inference. Strategy selection and deterministic risk approval remain separate. The analyst summarizes retrieved evidence. |
| Trading | The agent coordinates strategy, risk, and paper order lifecycle. PaperExecutionProvider simulates fills. Portfolio and ledger track cash and positions. The kill switch gates execution. |
| Workers and operations | Celery executes jobs from the same FastAPI codebase. Redis transports jobs and holds disposable caches. PostgreSQL enforces durable idempotency. Compose runs PostgreSQL, Redis, FastAPI, and Celery. |
| Security and configuration | Separate development, test, and production settings. Backend-only secrets, authorization, audit trails, structured logs, and monitoring. |
| Verification | API tests cover units, integrations, deterministic risk rules, replay and backtesting regressions, and security. Frontend checks cover routes, responsive behavior, lint, and strict types. |

## Phase 2 implementation

`apps/api/app/main.py` assembles FastAPI, the versioned routers, exact-origin CORS, structured request logging, and error handlers. Thin endpoint modules delegate to `services/`. The settings model validates environment boundaries. SQLAlchemy models are separate from HTTP response schemas. Alembic manages schema revisions and readiness checks that the API's expected revision is present.

PostgreSQL is authoritative for the private user, sessions, the paper account, and audit records. The CLI provisions the single user and initial funding atomically. Login throttling uses Redis with expiring counters. Redis and PostgreSQL have private Compose network addresses. FastAPI is published to host loopback for the local Next.js server.

The browser uses a Next.js same-origin rewrite for the API. The platform layout verifies the session through FastAPI and passes the session-bound CSRF token to the sign-out control. Account pages read the protected account summary through the typed API client. Database credentials and API deployment configuration are server-side. Authentication and session revocation stay in FastAPI.

## Phase 3 market data

The `MarketDataProvider` protocol separates the Upstox REST adapter and offline fixtures from the market service. The adapter calls fixed, documented read-only routes. It fetches the NSE BOD master without credentials. Upstox documents Analytics Token support for market quotes, history, option chains, market information, and market WebSocket access without a static IP. The backend-only `check_market` module probes the actual permissions of a configured token. [Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/) · [NSE instrument master](https://upstox.com/developer/api-documentation/instruments/)

A market service refreshes and persists contract metadata on first use and every 30 minutes of activity. Overview, Agent monitoring, AI Analyst, and live ML inference share the completed-candle service. It aligns broker bars to NSE timing windows, merges by candle start, and prefers same-session intraday responses when sources overlap. A shortened final slot completes at the exchange close. Each consumer can compare the newest verified slot with the latest expected completion boundary. Historical research retains its own range and coverage pipeline.

The Upstox client keeps a bounded process-local REST cache keyed by URL, sorted query parameters, and the exchange date for intraday candles. Historical candle responses have a 45-second TTL and intraday responses have a 15-second TTL. A request started before the latest expected completion is ineligible for reuse at the new boundary, even if its response arrived after that boundary. Session timing responses are keyed by date and have a 480-second TTL. Redis serves login throttling and readiness checks. Transport failures have bounded exponential retries. HTTP 429 uses the server's Retry-After value when supplied and imposes a cooldown before additional authenticated upstream calls.

The optional backend feed subscribes to the two supported indices in LTPC mode after obtaining a fresh, single-use V3 URL. It runs only during the documented NSE timing window, reconnects with backoff, and suppresses duplicate or out-of-order ticks across reconnects. REST remains available when the stream is disconnected or its tick is too old. A PostgreSQL observation key makes duplicate persistence idempotent. [Feed V3](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) · [Feed authorization](https://upstox.com/developer/api-documentation/get-market-data-feed-authorize-v3/) · [Market timings](https://upstox.com/developer/api-documentation/get-market-timings/)

The frontend consumes versioned typed responses through the existing authenticated proxy. The selected source, session state, connection state, and data freshness are independent. The offline provider is explicit. Live-provider errors return availability states without replacing observations with fixture data.
