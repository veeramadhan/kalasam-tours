import argparse
import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from time import monotonic

from pydantic_settings import SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.service import record
from app.brokers.base import IST, ProviderError
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.provider import UpstoxProvider
from app.cloud.telegram import deliver
from app.config import Settings
from app.core.database import build_engine
from app.equity.service import cycle, equity_windows, initialize_agent, snapshot
from app.intelligence.collect import collect
from app.models import User
from app.scanner.service import scan
from app.services.health import schema_state
from app.telegram.outbox import enqueue

LOCAL_DATABASE = "tradepilot_local_paper"


class LocalSettings(Settings):
    model_config = SettingsConfigDict(env_prefix="TRADEPILOT_", extra="ignore",
                                      hide_input_in_errors=True)
    local_equity_auto_entries: bool = False


def validate(settings):
    if (
        settings.cloud or settings.environment != "development"
        or settings.postgres_host not in {"127.0.0.1", "::1"}
        or settings.postgres_database != LOCAL_DATABASE
    ):
        raise ValueError("Use the dedicated loopback development database tradepilot_local_paper.")


def owner_id(db):
    owners = list(db.scalars(select(User.id).limit(2)))
    if len(owners) != 1:
        raise ValueError("The local paper database requires exactly one owner.")
    return owners[0]


def publish(stage, result):
    print(json.dumps({"stage": stage, **result}), flush=True)


async def repeat(stage, seconds, operation, quiet=()):
    previous = None
    while True:
        started = monotonic()
        try:
            result = await operation()
        except SQLAlchemyError:
            result = {"status": "database_unavailable"}
        if result.get("status") not in quiet and (result != previous or result.get("attempts")):
            publish(stage, result)
        previous = result
        await asyncio.sleep(max(1, seconds - (monotonic() - started)))


async def run(engine, settings, token, telegram, activated_at, *, intelligence=False):
    clients = [UpstoxClient(token) for _ in range(3 if intelligence else 2)]
    scanner, monitor = (UpstoxProvider(client) for client in clients[:2])

    async def scan_stocks():
        return await asyncio.to_thread(
            scan, engine, scanner, settings, now=datetime.now(UTC), telegram=telegram,
            local_nifty50=True, budget=90, capture_intelligence=intelligence,
        )

    async def monitor_equity():
        result = await asyncio.to_thread(
            cycle, engine, monitor, now=datetime.now(UTC), activated_at=activated_at,
            telegram=telegram, capture_intelligence=intelligence,
        )
        return {"status": result}

    async def send():
        return await deliver(engine, settings, outbox_only=True)

    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(repeat("scanner", 30, scan_stocks, ("waiting", "already_scanned")))
            tasks.create_task(repeat("paper", 15, monitor_equity))
            if intelligence:
                provider = UpstoxProvider(clients[2])

                async def collect_evidence():
                    return await asyncio.to_thread(
                        collect, engine, provider, now=datetime.now(UTC), telegram=telegram,
                    )

                tasks.create_task(repeat(
                    "intelligence", 30, collect_evidence,
                    ("waiting", "already_collected", "already_reported"),
                ))
            if telegram:
                tasks.create_task(repeat("telegram", 10, send, ("busy",)))
    finally:
        # asyncio.run joins the default executor on shutdown. Await any active
        # provider work before closing its HTTP clients.
        await asyncio.get_running_loop().shutdown_default_executor()
        for client in clients:
            client.close()


def main():
    parser = argparse.ArgumentParser(description="Local NIFTY 50 scanner and equity paper monitor")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Print the local paper ledger.")
    mode.add_argument("--check", action="store_true", help="Verify database and Upstox access.")
    parser.add_argument(
        "--send-telegram", action="store_true", help="Deliver to the configured chat.",
    )
    parser.add_argument("--intelligence", action="store_true",
                        help="Capture immutable evidence and run research-only comparisons.")
    args = parser.parse_args()

    logging.getLogger("httpx").disabled = True
    logging.getLogger("httpcore").setLevel(logging.CRITICAL + 1)
    try:
        settings = LocalSettings()
        validate(settings)
        if not args.status:
            token = settings.upstox_analytics_token
            token = token.get_secret_value() if token else ""
            if (settings.market_provider != "upstox" or not token
                    or any(not 33 <= ord(character) <= 126 for character in token)):
                raise ValueError("Set a valid Upstox analytics token and market provider.")
            if (settings.upstox_analytics_expires_on
                    and settings.upstox_analytics_expires_on < datetime.now(IST).date()):
                raise ValueError("Refresh the expired Upstox analytics token.")
            telegram_ready = settings.telegram_enabled and settings.telegram_configured
            if args.send_telegram and not telegram_ready:
                raise ValueError("Enable Telegram and configure the authorized private chat.")
        engine = build_engine(settings)
        try:
            if schema_state(engine) != "ready":
                raise ValueError("Apply the local database migrations first.")
            with Session(engine) as db:
                owner = owner_id(db)
                if args.status:
                    print(json.dumps(snapshot(db, owner)))
                    return 0
            if args.check:
                client = UpstoxClient(token)
                try:
                    windows = UpstoxProvider(client).session_windows(datetime.now(UTC), "NSE")
                except ProviderError as error:
                    publish("upstox", {"status": error.code})
                    return 1
                finally:
                    client.close()
                publish("upstox", {
                    "status": "ok",
                    "windows_ist": [
                        [start.astimezone(IST).isoformat(), end.astimezone(IST).isoformat()]
                        for start, end in windows
                    ],
                    "equity_windows_ist": [
                        [start.astimezone(IST).isoformat(), end.astimezone(IST).isoformat()]
                        for start, end in equity_windows(windows)
                    ],
                })
                return 0
            with Session(engine) as db, db.begin():
                if settings.local_equity_auto_entries:
                    initialize_agent(db, owner, datetime.now(UTC))
                startup_at = datetime.now(UTC)
                activated_at = startup_at if settings.local_equity_auto_entries else None
                startup = {
                    "status": "ready",
                    "balance": snapshot(db, owner)["balance"],
                    "automatic_entries": activated_at is not None,
                    "activated_at": activated_at.isoformat() if activated_at else None,
                    "telegram_enabled": args.send_telegram,
                }
                if args.intelligence:
                    startup["strategy_intelligence"] = True
                record(db, owner, "eq-paper-startup", startup_at.isoformat(), startup)
                if activated_at and args.send_telegram:
                    enqueue(
                        db, owner, f"equity:startup:{startup_at.isoformat()}", "stock_equity",
                        "Simulated NSE equity · local paper agent startup\n"
                        "Automatic paper trading ENABLED · simulated BUY/SELL only\n"
                        f"Portfolio balance ₹{startup['balance']} · planned risk ₹100/trade · "
                        "daily loss limit ₹200\n"
                        "Maximum 3 entries/day · maximum 1 open position · "
                        "monitor every 15 seconds\n"
                        "Fresh verified prices only · real broker orders, options, short selling "
                        "and leverage disabled.",
                        startup_at, expires=startup_at + timedelta(days=1),
                    )
            publish("startup", startup)
            options = {"intelligence": True} if args.intelligence else {}
            asyncio.run(run(engine, settings, token, args.send_telegram, activated_at, **options))
        finally:
            engine.dispose()
    except KeyboardInterrupt:
        return 0
    except ValueError as error:
        # Pydantic can include environment input in validation output.
        if type(error) is ValueError:
            print(str(error))
        else:
            print("Invalid local worker configuration.")
        return 2
    except Exception as error:
        publish("worker", {"status": "failed", "error_type": type(error).__name__})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
