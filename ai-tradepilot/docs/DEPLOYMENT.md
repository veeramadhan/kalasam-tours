# Deployment

## Phase 2 local deployment

The root README contains the Compose sequence and test commands. Only the API is published, on host loopback. PostgreSQL and Redis stay on the internal Docker network. Production settings require an HTTPS frontend origin for Secure cookies. Terminate TLS at the frontend, and configure the server-only API origin before building Next.js. The current Compose stack runs PostgreSQL, Redis, FastAPI, and an on-demand integration test profile. The API supervises the local background workers.

Before a remote deployment, configure TLS and database backup and restoration. Future worker monitoring will cover queue lag and retries.

## Upgrade an existing database to Phase 4

Run from the repository root. The dump contains account data and authentication hashes. Keep the backup private and retain it according to your recovery policy.

```bash
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
dc up -d --wait postgres redis
dc build api
umask 077
tradepilot_backup="$(mktemp -d)"
dc stop api
dc exec -T postgres pg_dump -U tradepilot -d tradepilot -Fc > "$tradepilot_backup/pre-phase4.dump"
test -s "$tradepilot_backup/pre-phase4.dump"
dc exec -T postgres pg_restore -l < "$tradepilot_backup/pre-phase4.dump"
dc run --rm --no-deps api alembic upgrade head
dc run --rm --no-deps api alembic current
dc run --rm --no-deps api alembic check
dc up -d --wait api
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
```

Stop if a command fails. A database revision mismatch returns readiness HTTP 503 with PostgreSQL status `migration_required`. The API logs the mismatch on startup and blocks normal requests and the position monitor. Restart the API after applying the migration. Leave the existing Compose volumes in place. Existing owners sign in with their existing private account.

## Phase 5 upgrade

Use the same backup and Compose migration sequence above for `0004_historical_research`. Upgrade to Alembic head before starting the rebuilt API. Leave the existing Compose volumes in place. Confirm `alembic current`, `alembic check`, and API readiness, then open **Strategy Lab** to synchronize a completed date range and run historical research.

The API process supervises one research worker. A PostgreSQL advisory lock prevents concurrent workers from processing separate jobs. The durable queue admits at most four running or queued jobs. An interrupted sync retains completed day checkpoints and resumes from the remaining dates. An interrupted evaluation restarts from saved inputs. Results, trades, and equity commit together. This requires no separate broker account, service, GPU, or subscription.

## Phase 6 upgrade

Follow the database backup and migration sequence above for `0005_ml_signal_research`. Rebuild the API so its CPU-only dependencies and OpenMP runtime are installed. Existing Postgres and Redis volumes remain in place. Verify API readiness and Alembic head before opening **AI Signals**. The existing research worker supervises preparation and training. No separate ML service or GPU is required.

## Phase 7 local Ollama

The optional Compose profile runs the official CPU-compatible Ollama image with no published port. Its internal network is shared with FastAPI. The model data volume is the same for the downloadable bootstrap and the isolated runtime. There is no host package or system-wide daemon installation.

Run from the repository root. The bootstrap binds Ollama to loopback **inside** its temporary container while fetching the model. The runtime is deliberately attached to the private internal network.

```bash
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
docker pull ollama/ollama:0.40.18
docker run --rm --cpus 4 --memory 5500m \
  -v tradepilot_ollama_models:/root/.ollama \
  -e OLLAMA_HOST=127.0.0.1:11434 -e OLLAMA_NO_CLOUD=1 \
  --entrypoint /bin/sh ollama/ollama:0.40.18 -ec '
    ollama serve >/tmp/bootstrap.log 2>&1 &
    server=$!
    trap "kill $server 2>/dev/null || true" EXIT
    for attempt in $(seq 1 30); do ollama list >/dev/null 2>&1 && break; sleep 1; done
    ollama pull qwen3:4b
  '
dc up -d --wait postgres redis
dc build api
# For an existing database, take the PostgreSQL backup described above before upgrading.
dc run --rm --no-deps api alembic upgrade head
dc --profile analyst up -d --wait ollama api
dc exec -T api alembic current
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
cd apps/web
npm ci
npm run dev
```

`TRADEPILOT_OLLAMA_BASE_URL`, `TRADEPILOT_OLLAMA_MODEL`, `TRADEPILOT_OLLAMA_TIMEOUT_SECONDS`, and `TRADEPILOT_OLLAMA_CONTEXT_TOKENS` are backend-only. The defaults are the Compose service alias `http://ollama:11434`, Qwen3 4B, 120 seconds, and 4,096 context tokens. An unavailable analyst never fails trading platform readiness. The service uses one parallel generation, four CPU threads, a 5,500 MiB container memory cap, and a 90-second keep-alive.

### Measured CPU benchmark

On November 24, 2026, the Intel i5-11320H host exposed eight logical CPUs, 14 GiB RAM, and no GPU device to the runtime. Qwen3 4B Q4_K_M model ID `359d7dd4bcda` occupied 2.5 GB on disk. Ollama reported a 3.2 GB CPU runner with a 4,096-token context. A 46-sample Docker benchmark measured a peak working set of 3,374 MiB and a peak of 404.3% CPU, where 100% is one core.

Through the authenticated Next.js proxy, a cold execution-risk question completed in 15.2 seconds and a warm seven-section market report in 61.5 seconds. Both used verified closed-session Upstox context. The benchmark checked every rendered evidence line against the corresponding backend snapshot. A previous report run omitted a draft evaluation, which triggered fallback. The final renderer supplies all report evidence from the snapshot so completeness does not depend on the model's evidence selection. The final model output passed validation in both probes. These measurements are two local observations and latency varies with prompt size and host load.

[Official Ollama Docker instructions](https://docs.ollama.com/docker) · [Qwen3 4B model](https://ollama.com/library/qwen3:4b)

## Phase 8 operation and recovery

Migration `0007_research_agent` adds `agent_state` and `agent_records`. It creates no
paper orders, fills, ledger postings, model approvals or configuration rows. Research
monitoring starts disabled. The authenticated **Agent Control Center** sets the index,
interval and strategy scope. Start enables research monitoring, Pause suspends it, and
Stop disables it. After a verified NSE close, the history option queues the most
recent verified trading date before today for each selected index and interval.
Historical ingestion accepts prior IST dates. Holidays and unverified sessions
do not produce automatic jobs. Use Strategy Lab for gaps and larger ranges.

The API supervises one agent loop. A PostgreSQL transaction advisory lock and a row
lock guard each monitoring pass. The worker derives candle boundaries from date-specific
Upstox NSE sessions in IST. Candle, notification and report records have scoped unique
keys. Pending jobs that pass their processing window are marked missed. A recovered
worker does not emit a current candidate from a candle whose freshness window has
elapsed. The final candle has a 90-second publication grace period. If it is still
missing, the daily report summarizes available cycles and records the miss when the
scheduled job can be resolved. An unknown calendar or offline provider disables
data processing. Redis has a
96 MiB limit with `noeviction`, which keeps login throttle keys from being silently
discarded under cache pressure. PostgreSQL holds durable work and history.

Open **Execution Permission** to inspect account and data prerequisites. Automatic
entries stay disabled. An option chain is observational and lacks a verified exchange
timestamp for executable displayed bid/ask. Manual paper preview continues to use the
existing deterministic engine and rejects `unverified_depth`. Underlying-index shadow
outcomes are measured in index points and separated from the paper account. The
separate **AI Analyst** can explain journal and daily-report facts on demand through the
existing single generation slot.

### Operate the Agent

- Set scope while paused or stopped. After starting, inspect the heartbeat and
  per-index completion times. The latest completed bar remains current until the
  next expected completion. A candidate can only be recorded within its separate
  research evaluation window.
- Check **Scheduled Jobs** for candle and delegated history work. Cancel an
  individual pending job there. Pause and Stop request cancellation of outstanding
  Agent history jobs and leave manual Strategy Lab jobs available.
- A sync is deferred when NSE opens or verification fails during execution.
  Checkpointed history survives a worker restart. The new worker takes the
  database lock and recovers unfinished work. Use Strategy Lab to retry an
  explicitly cancelled or terminally failed historical window.
- Inspect **Daily Research Reports**, **Notifications** and **Shadow Evaluation**
  for the available-cycle count, deduplicated alerts, and index-point outcomes.
  Use **Execution Permission** to confirm the research-only gate.

### Start and stop

From the repository root, use the application image built for the installed
Alembic revision. For a Phase 8-only database this is `0007_research_agent`.
When a checkout contains a later migration, use its documented rollout before
rebuilding the live API from that checkout.

```bash
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
dc --profile analyst up -d --wait postgres redis api ollama
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
npm --prefix apps/web run build -- --webpack
npm --prefix apps/web run start
# Stop Next.js with Ctrl+C, then stop the local containers.
dc --profile analyst stop
```

After shutdown or a Docker restart, run the same startup commands. A running monitoring
configuration resumes once the API starts and can verify the current session. An
expired or rejected Upstox token needs renewal in the backend environment. A local
Ollama restart reloads its model from the existing volume on the next request. A stale
heartbeat appears as recovery needed. For an unavailable broker, wait for the bounded
retry or correct the token and recreate the API.

### Private backup and disposable restore

Use an owner-only directory on a private disk. PostgreSQL contains the model registry
and its artifacts, historical research, account records, and analyst conversations.
Save the Compose and environment files to recover the pinned Ollama image and model
configuration. Re-download the pinned model using the Phase 7 bootstrap if its cache
volume is lost. Store the environment backup encrypted when moving it off the laptop.

```bash
umask 077
tradepilot_backup="$(mktemp -d /tmp/tradepilot-backup.XXXXXX)"
dc exec -T postgres pg_dump -U tradepilot -d tradepilot -Fc > "$tradepilot_backup/db.dump"
test -s "$tradepilot_backup/db.dump"
install -m 600 .env "$tradepilot_backup/environment"
install -m 600 infrastructure/docker-compose.yml "$tradepilot_backup/compose.yml"
dc exec -T postgres pg_restore -l < "$tradepilot_backup/db.dump"
scratch="tradepilot_restore_$(date +%s)"
dc exec -T postgres createdb -U tradepilot "$scratch"
dc exec -T postgres pg_restore --exit-on-error -U tradepilot -d "$scratch" < "$tradepilot_backup/db.dump"
dc exec -T postgres psql -U tradepilot -d "$scratch" -c 'TABLE alembic_version'
dc exec -T postgres psql -U tradepilot -d "$scratch" -c 'SELECT count(*) FROM historical_bars'
dc exec -T postgres dropdb -U tradepilot "$scratch"
```

In a real recovery, validate the scratch database first. Point the recovered application to
the validated database using its database setting or run a separate Compose project.

### Credential rotation

Replace the Upstox analytics token in owner-only `.env`, recreate the API, verify
read-only market calls, then revoke the superseded token through Upstox. To change the
PostgreSQL password, stop the API, connect to the existing cluster as the database user,
and use the interactive `psql` command `\password tradepilot`. Update the backend
environment and recreate dependent containers. Changing the Compose initialization
variable alone does not change the password in an existing PostgreSQL volume. For an
owner-password rotation, stop the API and run
`dc run --rm --no-deps api python -m app.setup_user --rotate-password`.
The interactive command replaces the password and revokes existing sessions in one
transaction. Restart the API after the command succeeds. Keep values out of command arguments, terminal
transcripts, Git, and any frontend environment variable.

### Phase 8 verification on November 25, 2026

The live API remained on `0007_research_agent`. During the open NSE session at
13:45 IST, NIFTY 50 and BANK NIFTY both reached the expected 13:45 completion for
5m and 15m candles and 13:15 for the 1h candles. The running 15m Agent matched
Overview and Analyst. The scheduler and read-only market paths covered 5m and 1h
without changing the running Agent's timeframe.

The scheduler and cancellation changes were verified on disposable PostgreSQL,
including holiday suppression, job deduplication, cancellation of delegated
work, deferral when the exchange opens, and orphaned-job recovery. An isolated
API container restart preserved running intent and advanced the Agent heartbeat.
Its offline provider correctly left market processing unavailable.

The live PostgreSQL backup restored into a separate scratch database. The
restore reproduced revision `0007_research_agent`, ₹10,000 cash, one opening
funding entry, zero paper orders, four draft models, and the Agent and historical
records. The existing PostgreSQL and Redis volumes stayed in service.

## Phase 10 private Telegram notifications

Telegram uses a dedicated bot, one private chat, and a single long-polling worker.
The worker reuses the API image, PostgreSQL and existing research records. It needs
outbound HTTPS to `api.telegram.org` and publishes zero ports. Telegram discovery
and the worker use the Telegram Bot API directly. No model runner or market-feed
subscription is needed. [Telegram Bot API](https://core.telegram.org/bots/api)

### Create a dedicated bot and discover the private chat ID

1. Open the verified [@BotFather](https://t.me/BotFather) account in Telegram. Send
   `/newbot`, choose a display name and a unique username ending in `bot`.
   Save the access token in a password manager.
2. In BotFather send `/setjoingroups`, select your bot, and choose **Disable**.
   Open your new bot using its username and press **Start** in your own private
   chat. Avoid public chat-ID lookup bots and third-party token tools.
3. Before starting the worker, run the following on a private terminal. The
   input is hidden and the script prints only the matching numeric chat ID.
   Run it again after sending a fresh `/start` if the update has expired.
   [Telegram bot setup](https://core.telegram.org/bots/tutorial)

```bash
python3 - <<'PY'
from getpass import GetPassWarning, getpass
import json
import re
from urllib.request import Request, urlopen
import warnings

warnings.simplefilter("error", GetPassWarning)
try:
    token = getpass("BotFather token (hidden): ").strip()
except GetPassWarning:
    raise SystemExit("Run this from a terminal with hidden input support.") from None
if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
    raise SystemExit("Invalid token format.")
request = Request(
    "https://api.telegram.org/bot" + token + "/getUpdates",
    data=b'{"timeout":0,"allowed_updates":["message"]}',
    headers={"Content-Type": "application/json"},
)
try:
    with urlopen(request, timeout=12) as response:
        result = json.load(response)
except Exception:
    raise SystemExit("Telegram lookup failed. Check the token and network locally.") from None
chats = set()
for update in result.get("result", []):
    message = update.get("message", {})
    chat, sender = message.get("chat", {}), message.get("from", {})
    if (chat.get("type") == "private" and chat.get("id") == sender.get("id")
            and sender.get("is_bot") is False and message.get("text") == "/start"):
        chats.add(chat["id"])
if len(chats) != 1:
    raise SystemExit("Expected one private chat. Use a new dedicated bot if ambiguous.")
print(next(iter(chats)))
PY
```

Edit the private `.env` file using a local editor. Use
`TRADEPILOT_TELEGRAM_ENABLED=true`, `TRADEPILOT_TELEGRAM_BOT_TOKEN`, and
`TRADEPILOT_TELEGRAM_CHAT_ID` with your discovered positive numeric ID. Set
`chmod 600 .env`. Keep the token out of terminal command arguments, shell
history, Git, client-side variables, and captured Compose environment output.
Compose injects the bot token and chat ID only into the Telegram worker.

### Roll out after the verified NSE session closes

From the repository root, keep PostgreSQL, Redis and their existing volumes.
Run the commands in order and stop on any nonzero exit. Keep the backup directory
private. Capture and validate the dump before the migration. The API replacement
briefly restarts the Agent, which resumes its existing durable mode.

```bash
set -e
dc() { docker compose --env-file .env -f infrastructure/docker-compose.yml "$@"; }
dc build api
umask 077
tradepilot_backup="$(mktemp -d)"
dc exec -T postgres pg_dump -U tradepilot -d tradepilot -Fc > "$tradepilot_backup/pre-phase10.dump"
test -s "$tradepilot_backup/pre-phase10.dump"
dc exec -T postgres pg_restore -l < "$tradepilot_backup/pre-phase10.dump" > /dev/null
dc run --rm --no-deps api alembic upgrade head
dc run --rm --no-deps api alembic current
dc up -d --no-deps --wait api
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
dc --profile telegram up -d telegram
dc --profile telegram ps telegram
```

Use the usual Next.js startup command if the frontend is down. A production
frontend needs a new build. Sign in, open **Agent Control Center → Telegram
Notifications**, and wait for **Connected**. Click **Send Test Notification**.
Confirm the history shows **sent** and the message arrives in your private chat.
A queued test indicates only that the web request succeeded. Then send `/help`
from that same chat. Pause delivery by stopping only the `telegram` service and
setting `TRADEPILOT_TELEGRAM_ENABLED=false` for the API's next rollout. Rotating
a token for the same bot and chat preserves the offset and queue. A different bot
or destination requires an intentional outbox reset with the worker stopped.

### Delivery and cloud operation

- The worker checks persisted Agent data every five seconds. Routine updates
  are tied to 15-minute session boundaries and expire at the next boundary or
  closing time. Holidays, uncertain calendar data, or a stale Agent heartbeat
  suppress the schedule. Opening and closing events use verified NSE windows.
- Candidate and result notifications use committed journal records. The
  15-minute and 45-minute horizons start at signal candle completion. The
  normal 5m and 15m configurations reuse the Agent candle series. A 1h signal
  needs an existing verified lower-timeframe observation at the exact endpoint.
  Missing observations and horizons beyond the same session explicitly report
  unavailable. Results describe underlying index points.
- PostgreSQL stores the update offset, event keys and delivery state. A worker
  restart recovers pending rows after their lease. Automatic sends stop after
  six attempts, use increasing delays for transient errors, and honor Telegram's
  `retry_after`. A network timeout or crash after Telegram accepts a send can
  still produce a duplicate when the worker retries. Telegram sendMessage has
  no client-supplied idempotency key. The worker rate-limits command replies,
  repeated health and regime alerts, and the frontend test action.
- Deploy exactly one replica per bot using the same private PostgreSQL database
  as the API. The database must support a session-level advisory lock with a
  dedicated connection. Grant outbound DNS and HTTPS, use a secret manager and
  private database networking, and enable managed backups. No webhook, inbound
  bot port, paid notification service, GPU, or extra Redis service is required.
  Track worker heartbeat, last successful poll, queued age, and terminal failure
  count. A complete database or Telegram outage can prevent Telegram alerts
  about that same outage.
