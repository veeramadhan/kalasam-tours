import asyncio
import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.database import build_engine
from app.models import TelegramState, User
from app.services.health import schema_state
from app.telegram.client import TelegramClient, TelegramError
from app.telegram.messages import command_text
from app.telegram.outbox import claim, enqueue, finish, project

LOCK = 382710
COMMAND_GAP = timedelta(seconds=3)


def authorized(update, chat_id):
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    chat, sender = message.get("chat"), message.get("from")
    if (
        not isinstance(chat, dict)
        or not isinstance(sender, dict)
        or chat.get("type") != "private"
        or chat.get("id") != chat_id
        or sender.get("id") != chat_id
        or sender.get("is_bot") is not False
    ):
        return None
    return message


class TelegramWorker:
    def __init__(self, engine, client, chat_id):
        self.engine = engine
        self.client = client
        self.chat_id = chat_id

    def transaction(self, operation, *args):
        with Session(self.engine) as db, db.begin():
            state = db.get(TelegramState, 1, with_for_update=True)
            return operation(db, state, *args)

    def initialize(self, destination):
        with Session(self.engine) as db, db.begin():
            state = db.get(TelegramState, 1)
            if state is None:
                db.add(TelegramState(id=1, started_at=datetime.now(UTC), destination=destination))
                return True
            return state.destination == destination

    def process_updates(self, db, state, updates, now):
        owner = db.scalar(select(User.id))
        valid = [
            item
            for item in updates
            if isinstance(item, dict)
            and type(item.get("update_id")) is int
            and 0 <= item["update_id"] < 2**63 - 1
        ]
        for item in sorted(valid, key=lambda update: update["update_id"]):
            update_id = item["update_id"]
            if state.next_offset is not None and update_id < state.next_offset:
                continue
            state.next_offset = update_id + 1
            state.last_update = now
            message = authorized(item, self.chat_id)
            if message is None or owner is None:
                continue
            sent_at = message.get("date")
            content = message.get("text")
            if (
                type(sent_at) is not int
                or sent_at < int(state.started_at.timestamp())
                or sent_at < int((now - timedelta(minutes=10)).timestamp())
                or not isinstance(content, str)
                or not content.startswith("/")
                or (state.last_command and now - state.last_command < COMMAND_GAP)
            ):
                continue
            state.last_command = now
            command = content.split(maxsplit=1)[0].lower()
            try:
                with db.begin_nested():
                    answer = command_text(db, owner, command, now)
            except Exception:
                answer = "The requested research data is temporarily unavailable."
            enqueue(
                db,
                owner,
                f"command:{update_id}:{sent_at}",
                "command",
                answer,
                now,
                expires=now + timedelta(minutes=10),
            )
        state.poll_ok = now
        state.poll_error = None

    @staticmethod
    def offset(db, state):
        # Telegram can randomize update IDs after a week without new updates.
        if state.last_update and datetime.now(UTC) - state.last_update >= timedelta(days=6):
            state.next_offset = None
        return state.next_offset

    async def poll(self):
        delay = 1
        while True:
            offset = await asyncio.to_thread(self.transaction, self.offset)
            try:
                updates = await self.client.updates(offset)
            except TelegramError as error:

                def mark_error(db, state, code):
                    state.poll_error = code

                await asyncio.to_thread(self.transaction, mark_error, error.code)
                await asyncio.sleep(max(error.retry_after, 60 if error.permanent else delay))
                delay = min(60, delay * 2)
            else:
                await asyncio.to_thread(
                    self.transaction, self.process_updates, updates, datetime.now(UTC)
                )
                delay = 1
                if not updates:
                    await asyncio.sleep(1)

    async def dispatch(self, lock_connection):
        projected_at = datetime.min.replace(tzinfo=UTC)
        while True:
            # Exit on a lost database session so a replacement can own the lock.
            await asyncio.to_thread(lock_connection.exec_driver_sql, "SELECT 1")
            now = datetime.now(UTC)
            if now - projected_at >= timedelta(seconds=5):

                def refresh(db, state):
                    state.heartbeat = now

                await asyncio.to_thread(self.transaction, refresh)
                try:
                    await asyncio.to_thread(self.transaction, project, now)
                except Exception:
                    logging.getLogger(__name__).warning("Telegram event projection unavailable")
                projected_at = now
            delivery = await asyncio.to_thread(self.transaction, claim, now)
            if delivery is None:
                await asyncio.sleep(1)
                continue
            identifier, message = delivery
            error = None
            try:
                await self.client.send(message)
            except TelegramError as failure:
                error = failure
            await asyncio.to_thread(self.transaction, finish, identifier, datetime.now(UTC), error)

    async def run(self, connection):
        async with self.client, asyncio.TaskGroup() as tasks:
            tasks.create_task(self.poll())
            tasks.create_task(self.dispatch(connection))


def main():
    # Token-bearing API URLs must never reach HTTP wire logs or tracebacks.
    logging.getLogger("httpx").disabled = True
    logging.getLogger("httpcore").setLevel(logging.CRITICAL + 1)
    try:
        settings = Settings()
        if settings.cloud:
            print("Use the scheduled research CLI for cloud Telegram delivery.")
            return 2
        if not settings.telegram_enabled:
            return 0
        if not settings.telegram_configured:
            print("Telegram worker requires a valid bot token and positive private chat ID.")
            return 2
        engine = build_engine(settings)
        try:
            if schema_state(engine, local=True) != "ready":
                print("Telegram worker requires the current PostgreSQL schema.")
                return 2
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                if not connection.scalar(text("select pg_try_advisory_lock(:key)"), {"key": LOCK}):
                    print("Telegram worker already active.")
                    return 2
                try:
                    chat = int(settings.telegram_chat_id.get_secret_value())
                    token = settings.telegram_bot_token.get_secret_value()
                    worker = TelegramWorker(engine, TelegramClient(token, chat), chat)
                    destination = sha256(f"{token.split(':')[0]}:{chat}".encode()).hexdigest()
                    if not worker.initialize(destination):
                        print("Telegram destination differs from the existing outbox binding.")
                        return 2
                    asyncio.run(worker.run(connection))
                finally:
                    if not connection.invalidated:
                        connection.execute(text("select pg_advisory_unlock(:key)"), {"key": LOCK})
        finally:
            engine.dispose()
    except KeyboardInterrupt:
        return 0
    except Exception:
        print("Telegram worker stopped after an internal failure.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
