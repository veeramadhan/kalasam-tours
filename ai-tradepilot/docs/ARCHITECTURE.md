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
