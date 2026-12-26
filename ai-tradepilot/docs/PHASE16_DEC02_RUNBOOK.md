# December 2, 2026 local equity paper runbook

All times are IST. Start before the first completed 15-minute slot. The Upstox preflight prints the exchange-verified windows for the day. Verify that the preflight reports the expected regular NSE window in `windows_ist` and the equity execution window ending at 15:15 IST in `equity_windows_ist`. Work from `~/Documents/ai-tradepilot` using the existing local paper database. If the ledger shows an open or unresolved position, investigate it before any activation. The worker holds the associated capital when a verified exit is unavailable.

## Start the prepared monitoring container

Phase 17 prepared `tradepilot-nifty50-local-worker-dec02-monitor` with the local
analytics credential, automatic entries disabled, and Telegram sending disabled.
Start it on December 2 if a worker is absent.

```bash
cd ~/Documents/ai-tradepilot
docker start tradepilot-nifty50-local-db
until docker exec tradepilot-nifty50-local-db pg_isready -h 127.0.0.1 \
  -U tradepilot -d tradepilot_local_paper >/dev/null; do sleep 1; done
docker start tradepilot-nifty50-local-worker-dec02-monitor
docker exec tradepilot-nifty50-local-worker-dec02-monitor python -m app.equity.local --status
docker exec tradepilot-nifty50-local-worker-dec02-monitor python -m app.equity.local --check
docker logs -f tradepilot-nifty50-local-worker-dec02-monitor
```

Confirm `automatic_entries=false`, a clear ledger, and the 15:15 IST execution
cutoff. Use the setup below to supply a fresh token or to prepare the approval-gated
restart. Docker retains the prepared container and logs after a stop.

## Set up a worker manually

Run in Bash. If a worker is already running, inspect its startup output and use that single worker. The commands retain the new container so its logs survive a stop. The database and ledger persist independently.

```bash
cd ~/Documents/ai-tradepilot
docker ps --format '{{.Names}}' | grep -E '^tradepilot-nifty50-local-worker' || true
```

If that lists no worker, continue in the same shell.

```bash
docker start tradepilot-nifty50-local-db
until docker exec tradepilot-nifty50-local-db pg_isready -h 127.0.0.1 \
  -U tradepilot -d tradepilot_local_paper >/dev/null; do sleep 1; done

export TRADEPILOT_ENVIRONMENT=development TRADEPILOT_RUNTIME_MODE=local
export TRADEPILOT_POSTGRES_HOST=127.0.0.1 TRADEPILOT_POSTGRES_PORT=55432
export TRADEPILOT_POSTGRES_DATABASE=tradepilot_local_paper
export TRADEPILOT_MARKET_PROVIDER=upstox TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES=false
TRADEPILOT_POSTGRES_PASSWORD="$(docker exec tradepilot-nifty50-local-db printenv POSTGRES_PASSWORD)"
export TRADEPILOT_POSTGRES_PASSWORD

read -rsp 'Upstox analytics token: ' TRADEPILOT_UPSTOX_ANALYTICS_TOKEN; printf '\n'
read -rp 'Upstox token expiration (YYYY-MM-DD, if known): ' TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON
if [[ -n "$TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON" ]]; then
  export TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON
else
  unset TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON
fi
export TRADEPILOT_UPSTOX_ANALYTICS_TOKEN
read -rsp 'Telegram bot token: ' TRADEPILOT_TELEGRAM_BOT_TOKEN; printf '\n'
read -rsp 'Authorized Telegram chat ID: ' TRADEPILOT_TELEGRAM_CHAT_ID; printf '\n'
export TRADEPILOT_TELEGRAM_ENABLED=true TRADEPILOT_TELEGRAM_BOT_TOKEN TRADEPILOT_TELEGRAM_CHAT_ID

phase16_worker() {
  local docker_options=()
  if [[ "$1" == "--detach" ]]; then
    docker_options=(-d --name "$2")
    shift 2
  else
    docker_options=(--rm)
  fi
  docker run "${docker_options[@]}" --network host \
    --mount "type=bind,source=$PWD/apps/api,target=/local-api,readonly" -w /local-api \
    -e PYTHONPATH=/local-api -e TRADEPILOT_ENVIRONMENT -e TRADEPILOT_RUNTIME_MODE \
    -e TRADEPILOT_POSTGRES_HOST -e TRADEPILOT_POSTGRES_PORT -e TRADEPILOT_POSTGRES_DATABASE \
    -e TRADEPILOT_POSTGRES_PASSWORD -e TRADEPILOT_MARKET_PROVIDER \
    -e TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES -e TRADEPILOT_UPSTOX_ANALYTICS_TOKEN \
    -e TRADEPILOT_UPSTOX_ANALYTICS_EXPIRES_ON -e TRADEPILOT_TELEGRAM_ENABLED \
    -e TRADEPILOT_TELEGRAM_BOT_TOKEN -e TRADEPILOT_TELEGRAM_CHAT_ID \
    tradepilot-phase15b-tests-tests:latest python -m app.equity.local "$@"
}

phase16_worker --status
phase16_worker --check
```

If the prepared monitoring container is absent, use these commands after both checks pass and the ledger is clear.

```bash
phase16_worker --detach tradepilot-nifty50-local-worker-dec02-monitor --send-telegram
docker logs -f tradepilot-nifty50-local-worker-dec02-monitor
```

Look for `"automatic_entries": false` and `"activated_at": null`. Ctrl+C detaches from the log stream. The first scan should cover 50/50. Opening or closing quote depth can fail independently of candle coverage. Check the Telegram summary and delivery status before assuming messages were received.

## Only after explicit approval

Use the same shell, credentials, source checkout, and dedicated database. Recheck ledger and calendar, stop the monitoring worker, and start the approved worker with persisted logs. Activation applies only to completed slots strictly after startup. The simulator requires a matching last-trade observation after the signal cutoff, at most 30 seconds old, and both the observation and modeled BUY price must pass the original entry zone. Setup and monitoring use market-data access only.

```bash
phase16_worker --status
phase16_worker --check

docker stop tradepilot-nifty50-local-worker-dec02-monitor
TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES=true \
  phase16_worker --detach tradepilot-nifty50-local-worker-dec02-approved --send-telegram
docker logs -f tradepilot-nifty50-local-worker-dec02-approved
```

Confirm the startup line says `"automatic_entries": true` and carries a UTC activation timestamp. Read ledger state via `phase16_worker --status`. Keep the worker running through session close and the Telegram outbox delivery. On December 2 the local simulator uses a conservative 15:15 IST continuous-market cutoff for all equities because NSE transitions auction-eligible cash securities out of continuous trading at 15:15. The 15:00 signal cutoff is outside the entry window and the 15:10 five-minute candle is the scheduled square-off opportunity. At 15:15, check the equity close report and confirm the ledger has neither an open nor unresolved position. The scanner may continue through its separate research window. If the mark is missing or unverified, the worker records an unresolved exit and holds the capital. Treat that as a blocker to subsequent activation.

Paper controls are ₹10,000 starting capital, up to ₹100 planned risk per trade including modeled costs, a ₹200 daily loss threshold, at most three entries per day, one open position, and long-only fully funded equity. Costs are 5 bps adverse slippage and 10 bps modeled fees per side. Gaps between verified marks can exceed planned risk. Options `unverified_depth` restrictions remain in place.
