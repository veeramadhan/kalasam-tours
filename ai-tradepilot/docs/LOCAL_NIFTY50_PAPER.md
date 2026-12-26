# Local NIFTY 50 scanner and equity paper monitor

Run these commands from the original `ai-tradepilot` checkout. The worker uses an isolated PostgreSQL database, an Upstox analytics token and, optionally, the configured private Telegram chat. It has no order submission path. Supabase Cron is independent of this worker.

## First startup

The commands use Docker on Linux. They use the cached TradePilot regression image for Python dependencies and mount this checkout's API source read-only. If that image is unavailable, build it with `docker build --target test -t tradepilot-phase15b-tests-tests:latest apps/api`.

```bash
cd ~/Documents/ai-tradepilot
export TRADEPILOT_POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export TRADEPILOT_ENVIRONMENT=development TRADEPILOT_RUNTIME_MODE=local
export TRADEPILOT_POSTGRES_HOST=127.0.0.1 TRADEPILOT_POSTGRES_PORT=55432
export TRADEPILOT_POSTGRES_DATABASE=tradepilot_local_paper
export TRADEPILOT_MARKET_PROVIDER=upstox

docker volume create tradepilot-nifty50-local-data
POSTGRES_PASSWORD="$TRADEPILOT_POSTGRES_PASSWORD" docker run -d --name tradepilot-nifty50-local-db \
  -p 127.0.0.1:55432:5432 -v tradepilot-nifty50-local-data:/var/lib/postgresql/data \
  -e POSTGRES_USER=tradepilot -e POSTGRES_DB=tradepilot_local_paper \
  -e POSTGRES_PASSWORD postgres:17

until docker exec tradepilot-nifty50-local-db pg_isready -h 127.0.0.1 \
  -U tradepilot -d tradepilot_local_paper >/dev/null; do sleep 1; done

tradepilot_local() {
  docker run --rm -it --network host \
    --mount "type=bind,source=$PWD/apps/api,target=/local-api,readonly" -w /local-api \
    -e PYTHONPATH=/local-api -e TRADEPILOT_ENVIRONMENT -e TRADEPILOT_RUNTIME_MODE \
    -e TRADEPILOT_POSTGRES_HOST -e TRADEPILOT_POSTGRES_PORT -e TRADEPILOT_POSTGRES_DATABASE \
    -e TRADEPILOT_POSTGRES_PASSWORD -e TRADEPILOT_MARKET_PROVIDER \
    -e TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES \
    -e TRADEPILOT_UPSTOX_ANALYTICS_TOKEN -e TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON \
    -e TRADEPILOT_TELEGRAM_ENABLED -e TRADEPILOT_TELEGRAM_BOT_TOKEN -e TRADEPILOT_TELEGRAM_CHAT_ID \
    tradepilot-phase15b-tests-tests:latest "$@"
}

tradepilot_local alembic upgrade head
tradepilot_local python -m app.setup_user
```

For an existing installation, start the database container and load its password into the shell without printing it. Export the other settings and define `tradepilot_local` as above. The migration and owner setup steps are only needed on a new database.

```bash
docker start tradepilot-nifty50-local-db
TRADEPILOT_POSTGRES_PASSWORD="$(docker exec tradepilot-nifty50-local-db printenv POSTGRES_PASSWORD)"
export TRADEPILOT_POSTGRES_PASSWORD
```

```bash
read -rsp 'Upstox analytics token: ' TRADEPILOT_UPSTOX_ANALYTICS_TOKEN; echo
export TRADEPILOT_UPSTOX_ANALYTICS_TOKEN
tradepilot_local python -m app.equity.local --check

read -rsp 'Telegram bot token: ' TRADEPILOT_TELEGRAM_BOT_TOKEN; echo
read -rp 'Authorized private Telegram chat ID: ' TRADEPILOT_TELEGRAM_CHAT_ID
export TRADEPILOT_TELEGRAM_ENABLED=true TRADEPILOT_TELEGRAM_BOT_TOKEN TRADEPILOT_TELEGRAM_CHAT_ID
tradepilot_local python -m app.equity.local --send-telegram
```

Drop `--send-telegram` to scan without publishing. Use `tradepilot_local python -m app.equity.local --status` to inspect the ledger. Use Ctrl+C to stop a foreground worker.

For the detached worker already started from this checkout, use these commands to inspect it. Stop that worker with `docker stop tradepilot-nifty50-local-worker` before starting another one.

```bash
docker logs -f tradepilot-nifty50-local-worker
docker exec tradepilot-nifty50-local-worker python -m app.equity.local --status
```

## Activate or restart after approval

From the original checkout, export the database password, analytics token, and private Telegram settings and define `tradepilot_local` using the commands above. Stop the existing detached worker before starting the new process. The database and paper ledger persist across restarts.

```bash
cd ~/Documents/ai-tradepilot
export TRADEPILOT_ENVIRONMENT=development TRADEPILOT_RUNTIME_MODE=local
export TRADEPILOT_POSTGRES_HOST=127.0.0.1 TRADEPILOT_POSTGRES_PORT=55432
export TRADEPILOT_POSTGRES_DATABASE=tradepilot_local_paper TRADEPILOT_MARKET_PROVIDER=upstox
export TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES=true
tradepilot_local python -m app.equity.local --check
docker stop tradepilot-nifty50-local-worker
tradepilot_local python -m app.equity.local --send-telegram
```

For a foreground restart, stop the previous process with Ctrl+C and rerun the final command. Use `TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES=false` to restart in monitoring mode. The startup log shows the effective setting and UTC activation time. Every enabled startup ignores slots completed at or before its activation time. Existing paper positions are monitored in either mode.

## Behavior

- The scanner checks for new completed 15-minute NSE slots and writes one consolidated summary per slot. It resolves exactly 50 NIFTY 50 equity instruments plus the benchmark and reports verified coverage. Missing or stale data appears in coverage. An incomplete instrument catalog fails closed.
- Automatic entries default to disabled. The local opt-in creates an equity-only agent mode in the dedicated development database. It refuses to take over an existing options or research agent.
- The scanner records the completed candle's close as the signal reference. An entry requires a separate Upstox last-trade observation newer than the signal cutoff and at most 30 seconds old. Entries use the observed price with adverse slippage. Both the observed and modeled price must satisfy the signal zone. Missing data leaves the ledger flat and produces a deduplicated rejection where there is a candidate.
- The separate equity ledger starts with ₹10,000. The model supports one long position, three entries per IST day, up to ₹100 planned stop risk including modeled costs and a ₹200 daily loss threshold. Slippage is 5 basis points and fees are 10 basis points per side. A price gap between observed trades can exceed planned risk.
- Position monitoring checks Upstox last-trade quotes every 15 seconds. Stop, target and final-five-minute square-off fills use a verified quote, adverse slippage and modeled charges. An unresolved exit holds the capital and blocks subsequent entries. See [Phase 19 activation](PHASE19_LOCAL.md) for the dashboard and updated worker commands.
- With Telegram enabled, an automatic-entry startup confirms the paper-only mode and limits. BUY, SELL and deduplicated rejected-entry notifications include available execution details, charges, realized P&L and remaining cash/balance; rejected entries explicitly show that no quantity or fill was executed.
