import asyncio
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from time import monotonic

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import TelegramDelivery, User
from app.telegram.client import TelegramClient, TelegramError
from app.telegram.outbox import claim, enqueue, finish, project
from app.telegram.worker import LOCK, TelegramWorker


async def deliver(engine, settings, *, test_id=None, outbox_only=False):
    if not settings.telegram_configured:
        return {"status": "invalid_configuration", "attempts": 0}
    chat = int(settings.telegram_chat_id.get_secret_value())
    token = settings.telegram_bot_token.get_secret_value()
    destination = sha256(f"{token.split(':')[0]}:{chat}".encode()).hexdigest()
    worker = TelegramWorker(engine, TelegramClient(token, chat), chat)
    deadline = monotonic() + 25
    send_timeout = 8
    event_key = f"cloud-test:{test_id}" if test_id else None
    async with worker.client:
        # Also prevents sharing a database/outbox with the local Telegram sender.
        with Session(engine) as db, db.begin():
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK}):
                return {"status": "busy", "attempts": 0}
            if not worker.initialize(destination):
                return {"status": "destination_mismatch", "attempts": 0}

            def refresh(db, state, now):
                state.heartbeat = now
                if event_key is None:
                    if not outbox_only:
                        project(db, state, now, scheduled=True)
                    return
                owner = db.scalar(select(User.id))
                if owner is not None:
                    enqueue(
                        db, owner, event_key, "test",
                        f"TradePilot AI · CLOUD DELIVERY TEST · GitHub Actions run {test_id}", now,
                    )

            worker.transaction(refresh, datetime.now(UTC))
            attempts = 0
            failed = 0
            delivered = 0
            claim_cloud = partial(claim, cloud=True, event_key=event_key)
            while attempts < 8 and deadline - monotonic() >= send_timeout:
                delivery = worker.transaction(claim_cloud, datetime.now(UTC))
                if delivery is None:
                    break
                identifier, message = delivery
                error = None
                try:
                    await asyncio.wait_for(worker.client.send(message), timeout=send_timeout)
                except TimeoutError:
                    error = TelegramError("delivery_unconfirmed", permanent=True)
                except TelegramError as failure:
                    error = failure
                    if failure.code in {"network_error", "upstream_unavailable"}:
                        error = TelegramError("delivery_unconfirmed", permanent=True)
                worker.transaction(finish, identifier, datetime.now(UTC), error)
                attempts += 1
                if error and error.permanent:
                    failed += 1
                if error is None:
                    delivered += 1
                if error and (
                    error.retry_after or error.code in {"authentication_failed", "chat_unavailable"}
                ):
                    break
                await asyncio.sleep(1.05)
            if event_key is not None:
                status = db.scalar(
                    select(TelegramDelivery.status).where(TelegramDelivery.event_key == event_key)
                )
                return {
                    "status": "ok" if status == "sent" else status or "missing_owner",
                    "attempts": attempts,
                }
            return {
                "status": "delivery_failed" if failed else "ok",
                "attempts": attempts,
                "delivered": delivered,
                "failed": failed,
            }
