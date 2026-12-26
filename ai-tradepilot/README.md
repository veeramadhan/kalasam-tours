# AI TradePilot

A private research terminal for Indian index options. The Next.js workspace has ten authenticated pages. FastAPI verifies sessions, serves Upstox market research, and owns the ₹10,000 virtual account and risk controls. Manual paper fills require verified execution depth.

## Run locally on Ubuntu

Install Docker Engine with the Docker Compose v2 plugin, OpenSSL, and Node.js 20.9 or newer with npm. From the repository root, create the local configuration once.

```bash
umask 077
test -f .env || cp .env.example .env
if [ -z "$(sed -n 's/^TRADEPILOT_POSTGRES_PASSWORD=//p' .env)" ]; then
  sed -i "s/^TRADEPILOT_POSTGRES_PASSWORD=$/TRADEPILOT_POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env
fi
```

For an existing database, follow the [backup and migration procedure](docs/DEPLOYMENT.md#upgrade-an-existing-database-to-phase-4). For a new database, start the data services, apply the migrations, start the API, and set up your one private user. The setup command prompts for a username and password and funds the virtual account once.

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --wait postgres redis
docker compose --env-file .env -f infrastructure/docker-compose.yml build api
docker compose --env-file .env -f infrastructure/docker-compose.yml run --rm --no-deps api alembic upgrade head
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --wait api
docker compose --env-file .env -f infrastructure/docker-compose.yml exec api python -m app.setup_user
```

Start Next.js in a separate terminal.

```bash
cd apps/web
npm ci
npm run dev
```

Open `http://127.0.0.1:3000/login` and use the account you created. Keep the same hostname as `TRADEPILOT_FRONTEND_ORIGIN`. For a different frontend port, update that origin in `.env`, restart the API, and pass the port to Next.js. For a different backend port, set the server-only `TRADEPILOT_API_ORIGIN` in `apps/web/.env.local` before starting or building Next.js.

## Verify

From the repository root with PostgreSQL and Redis running:

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml ps
docker compose --env-file .env -f infrastructure/docker-compose.yml exec api alembic current
docker compose --env-file .env -f infrastructure/docker-compose.yml exec api alembic check
docker compose --env-file .env -f infrastructure/docker-compose.yml run --rm --build tests
docker compose --env-file .env -f infrastructure/docker-compose.yml run --rm tests ruff check .
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
cd apps/web
npm run lint -- --max-warnings=0
npm run typecheck
npm run build
npm start
```

The backend suite creates a disposable database and uses Redis database 15 for rate-limit tests. To run the frontend integration test, use a disposable account and the running frontend. From `apps/web`:

```bash
read -r -p 'Test username: ' TRADEPILOT_TEST_USERNAME
read -r -s -p 'Test password: ' TRADEPILOT_TEST_PASSWORD
printf '\n'
export TRADEPILOT_TEST_USERNAME TRADEPILOT_TEST_PASSWORD
npm run test:auth
unset TRADEPILOT_TEST_PASSWORD TRADEPILOT_TEST_USERNAME
```

Stop the stack with `docker compose --env-file .env -f infrastructure/docker-compose.yml down` from the repository root. Named volumes retain data.

See [architecture](docs/ARCHITECTURE.md), [API contracts](docs/API_CONTRACTS.md), and the [implementation plan](docs/IMPLEMENTATION_PLAN.md).

## Upstox read-only market data

The default `offline` provider serves labeled fixtures. To opt in, generate an **Analytics Token** from Upstox Developer Apps. The token is only passed to FastAPI by Compose. Keep it out of the frontend environment, source control, and shell command arguments. [Upstox Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/)

After creating the local `.env` as above, run from the repository root in Bash. The input is hidden and the replacement file has owner-only permissions.

```bash
umask 077
read -rsp 'Upstox Analytics Token: ' tradepilot_token
printf '\n'
if [ -n "$tradepilot_token" ]; then
  tradepilot_env=$(mktemp .env.XXXXXX)
  if awk '!/^(TRADEPILOT_MARKET_PROVIDER|TRADEPILOT_UPSTOX_ANALYTICS_TOKEN)=/' .env > "$tradepilot_env" &&
      printf '%s\n' 'TRADEPILOT_MARKET_PROVIDER=upstox' \
        "TRADEPILOT_UPSTOX_ANALYTICS_TOKEN=$tradepilot_token" >> "$tradepilot_env"; then
    mv "$tradepilot_env" .env
  else
    rm -f "$tradepilot_env"
  fi
fi
unset tradepilot_token tradepilot_env
chmod 600 .env
```

Apply the additive migration and check access from the API container. The probe reports fixed status codes for the instrument master, quotes, history, timings, option chain, and a fresh V3 WebSocket handshake. It exits nonzero if a required probe fails.

```bash
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
dc up -d --wait postgres redis
dc build api
dc run --rm --no-deps api alembic upgrade head
dc run --rm --no-deps api python -m app.check_market
dc up -d --wait api
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
```

After signing in, open **Overview** or **Market Intelligence** for Upstox index quotes and completed 5m, 15m, and 1h candles. **Options Chain** displays exchange expiries and premiums, open interest, lot sizes, and available Greeks. The chain reports when the provider omits source timestamps and shows the API receipt time separately.

The market pages show an unavailable state when the backend uses `TRADEPILOT_MARKET_PROVIDER=offline` or Upstox fails. `TRADEPILOT_MARKET_STREAM_ENABLED=false` uses REST polling only. Paper entries and exits require verified exchange-timestamped bid/ask depth. The current live adapter reports it as unavailable.

Run `npm run test:market` and `npm run test:paper` from `apps/web` to verify the market screens and paper workflow in headless Chrome through the Next.js API proxy. Each suite starts an isolated fixture backend and uses `google-chrome` by default. Set `CHROME_BIN` to use a different Chrome or Chromium executable.

## Historical Strategy Lab

Apply Alembic head before starting the Phase 5 API. In **Strategy Lab**, select the index, interval and date range, synchronize history, then run a strategy against at least ten complete sessions. Results use modeled underlying-index fills and a separate balance. Options P&L remains unavailable with the current expired-history permissions. Run `npm run test:research` in `apps/web` for the Strategy Lab browser regression. [Phase 5 research audit and assumptions](docs/IMPLEMENTATION_PLAN.md#phase-5-historical-research)

## Machine learning signals

Open **AI Signals** to prepare a chronological index dataset, fit CPU models, and inspect held-out metrics. Explicit approval activates research inference only. Training defaults to the past year, subject to verified coverage. Starting model versions are drafts. Use `npm run test:ml` for the authenticated browser workflow with deterministic fixtures. [Model methodology and verified results](docs/AI_RESEARCH.md)

## Local AI Market Analyst

Open **AI Analyst** to preview timestamped evidence, ask a question, or request a structured market report. On Overview, analysis starts only on request. The local model selects verified evidence, and the backend renders facts and citations. The analyst has no write access to ML approval, paper risk settings, or execution. [Ollama setup and startup commands](docs/DEPLOYMENT.md#phase-7-local-ollama)


## Research Agent operations

Use **Agent Control Center** to manage research scope, monitoring, scheduled jobs
and notifications. The Phase 8 operating guide covers startup, recovery, API
health, credential rotation, and a private PostgreSQL backup and scratch restore.
[Phase 8 operating guide](docs/DEPLOYMENT.md#phase-8-operation-and-recovery)
