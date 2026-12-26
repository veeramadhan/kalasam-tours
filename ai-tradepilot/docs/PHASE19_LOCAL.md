# Phase 19 local activation

Use the original checkout on Linux. Keep the existing options stack and both PostgreSQL databases. Run the worker restart outside the verified NSE session. No migrations or owner setup are required for the Phase 19 changes. The authenticated dashboard username must match the dedicated equity database's sole owner username.

## Equity worker

Run this in a terminal with Docker access. Use the already configured Upstox and Telegram credentials when prompted.

```bash
cd ~/Documents/ai-tradepilot
export TRADEPILOT_ENVIRONMENT=development TRADEPILOT_RUNTIME_MODE=local
export TRADEPILOT_POSTGRES_HOST=127.0.0.1 TRADEPILOT_POSTGRES_PORT=55432
export TRADEPILOT_POSTGRES_DATABASE=tradepilot_local_paper TRADEPILOT_MARKET_PROVIDER=upstox
TRADEPILOT_POSTGRES_PASSWORD="$(docker exec tradepilot-nifty50-local-db printenv POSTGRES_PASSWORD)"
read -rsp 'Upstox analytics token: ' TRADEPILOT_UPSTOX_ANALYTICS_TOKEN; echo
read -rsp 'Telegram bot token: ' TRADEPILOT_TELEGRAM_BOT_TOKEN; echo
read -rp 'Telegram private chat ID: ' TRADEPILOT_TELEGRAM_CHAT_ID
export TRADEPILOT_POSTGRES_PASSWORD TRADEPILOT_UPSTOX_ANALYTICS_TOKEN
export TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES=true TRADEPILOT_TELEGRAM_ENABLED=true
export TRADEPILOT_TELEGRAM_BOT_TOKEN TRADEPILOT_TELEGRAM_CHAT_ID

tradepilot_local() {
  docker run --rm --network host \
    --mount "type=bind,source=$PWD/apps/api,target=/local-api,readonly" -w /local-api \
    -e PYTHONPATH=/local-api -e TRADEPILOT_ENVIRONMENT -e TRADEPILOT_RUNTIME_MODE \
    -e TRADEPILOT_POSTGRES_HOST -e TRADEPILOT_POSTGRES_PORT -e TRADEPILOT_POSTGRES_DATABASE \
    -e TRADEPILOT_POSTGRES_PASSWORD -e TRADEPILOT_MARKET_PROVIDER \
    -e TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES -e TRADEPILOT_UPSTOX_ANALYTICS_TOKEN \
    -e TRADEPILOT_TELEGRAM_ENABLED -e TRADEPILOT_TELEGRAM_BOT_TOKEN -e TRADEPILOT_TELEGRAM_CHAT_ID \
    tradepilot-phase18a-final2-tests:latest "$@"
}
tradepilot_local python -m app.equity.local --status
tradepilot_local python -m app.equity.local --check
```

After both checks pass and outside the session, stop the currently running worker and start exactly one updated worker.

```bash
docker stop tradepilot-nifty50-local-worker-dec02-telegram
tradepilot_local python -m app.equity.local --send-telegram
```

## Local dashboard

Keep the options PostgreSQL and Redis services running. This example runs an additional loopback-only dashboard API on port 8001. It uses the existing options database for sessions and the options balance. The equity connection uses read-only PostgreSQL transactions on the dedicated database.

```bash
cd ~/Documents/ai-tradepilot
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
export TRADEPILOT_POSTGRES_HOST="$(docker inspect -f '{{(index .NetworkSettings.Networks "tradepilot_data").IPAddress}}' "$(dc ps -q postgres)")"
phase19_redis_ip="$(docker inspect -f '{{(index .NetworkSettings.Networks "tradepilot_data").IPAddress}}' "$(dc ps -q redis)")"
export TRADEPILOT_REDIS_URL="redis://$phase19_redis_ip:6379/0"
TRADEPILOT_POSTGRES_PASSWORD="$(dc exec -T postgres printenv POSTGRES_PASSWORD)"
TRADEPILOT_EQUITY_DASHBOARD_PASSWORD="$(docker exec tradepilot-nifty50-local-db printenv POSTGRES_PASSWORD)"
export TRADEPILOT_POSTGRES_PASSWORD TRADEPILOT_EQUITY_DASHBOARD_PASSWORD
docker run --rm --network host \
  --mount "type=bind,source=$PWD/apps/api,target=/local-api,readonly" -w /local-api \
  -e PYTHONPATH=/local-api -e TRADEPILOT_ENVIRONMENT=development \
  -e TRADEPILOT_POSTGRES_HOST -e TRADEPILOT_POSTGRES_PASSWORD -e TRADEPILOT_REDIS_URL \
  -e TRADEPILOT_EQUITY_DASHBOARD_PASSWORD -e TRADEPILOT_MARKET_PROVIDER=offline \
  -e TRADEPILOT_LOCAL_BACKGROUND_WORKERS=false \
  -e TRADEPILOT_FRONTEND_ORIGIN=http://127.0.0.1:3000 \
  tradepilot-phase18a-final2-tests:latest \
  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
```

Start or restart Next.js in another terminal and sign in at `http://127.0.0.1:3000/dashboard`.

```bash
cd ~/Documents/ai-tradepilot/apps/web
TRADEPILOT_API_ORIGIN=http://127.0.0.1:8001 npm run dev
```

## Interpretation

Quote polling observes discrete last trades. A gap, connectivity outage or stale last trade can delay an exit or cause a loss beyond the planned amount. If the session ends before an eligible quote arrives, the ledger keeps the position unresolved and blocks new entries. A stale dashboard valuation shows the last recorded mark and its timestamp.

The historical equity curve, daily returns and drawdown use closed trades after modeled charges. They exclude intratrade mark fluctuations. Historical trades without a recorded market regime use the unverified group. The analytics report observed results and leave strategy rules unchanged.
