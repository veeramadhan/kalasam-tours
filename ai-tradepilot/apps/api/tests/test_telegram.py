import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.agent.service import record
from app.brokers.base import IST
from app.models import (
    AgentRecord,
    AgentState,
    PaperLedger,
    PaperOrder,
    TelegramDelivery,
    TelegramState,
    TradingAccount,
    User,
)
from app.telegram.client import TelegramClient, TelegramError
from app.telegram.messages import command_text
from app.telegram.outbox import MAX_ATTEMPTS, claim, enqueue, finish, next_update, project
from app.telegram.worker import TelegramWorker
from tests.test_analyst import auth

START = datetime(2026, 11, 25, 9, 15, tzinfo=IST)
END = START.replace(hour=15, minute=30)
TOKEN = "1234:synthetic-test-secret"
CHAT = 123456


def update_message(number, now, command="/status", *, sender=CHAT, chat=CHAT, kind="private"):
    return {
        "update_id": number,
        "message": {
            "text": command,
            "date": int(now.timestamp()),
            "from": {"id": sender, "is_bot": False},
            "chat": {"id": chat, "type": kind},
        },
    }


@pytest.fixture
def bot(database):
    owner = database.scalar(select(User.id))
    state = TelegramState(id=1, started_at=START - timedelta(hours=1), destination="test")
    database.add(state)
    database.commit()
    return owner, state


def deliveries(db, kind=None):
    query = select(TelegramDelivery).order_by(TelegramDelivery.created_at, TelegramDelivery.id)
    return list(db.scalars(query.where(TelegramDelivery.kind == kind) if kind else query))


def test_http_telegram_429_timeout_and_secret_redaction(caplog):
    seen = []

    def handler(request):
        seen.append((request.url.path.rsplit("/", 1)[1], json.loads(request.content)))
        if len(seen) == 1:
            return httpx.Response(200, json={"ok": True, "result": []})
        if len(seen) == 2:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "description": TOKEN,
                    "parameters": {"retry_after": 81},
                },
            )
        raise httpx.ReadTimeout(TOKEN, request=request)

    async def run():
        async with TelegramClient(TOKEN, CHAT, httpx.MockTransport(handler)) as client:
            assert await client.updates(22) == []
            with pytest.raises(TelegramError) as error:
                await client.send("Test")
            assert error.value.code == "rate_limited" and error.value.retry_after == 81
            with pytest.raises(TelegramError) as error:
                await client.send("Test")
            assert error.value.code == "network_error"
            assert TOKEN not in str(error.value)

    caplog.set_level(logging.INFO, logger="httpx")
    asyncio.run(run())
    assert seen == [
        ("getUpdates", {"timeout": 20, "limit": 100, "allowed_updates": ["message"], "offset": 22}),
        ("sendMessage", {"chat_id": CHAT, "text": "Test"}),
        ("sendMessage", {"chat_id": CHAT, "text": "Test"}),
    ]
    assert TOKEN not in caplog.text


def test_private_sender_allowlist_offsets_and_command_rate_limit(database, bot):
    owner, state = bot
    worker = TelegramWorker(database.bind, None, CHAT)
    now = START + timedelta(minutes=30)
    updates = [
        update_message(101, now, sender=CHAT + 1),
        update_message(102, now, chat=CHAT + 1),
        update_message(103, now, kind="group"),
        update_message(104, now, "/balance"),
        update_message(105, now, "/risk"),
    ]
    worker.transaction(worker.process_updates, list(reversed(updates)), now)
    database.refresh(state)
    assert state.next_offset == 106
    rows = deliveries(database, "command")
    assert len(rows) == 1 and "Paper cash ₹10000" in rows[0].message
    replacement = TelegramWorker(database.bind, None, CHAT)
    replacement.transaction(replacement.process_updates, updates, now + timedelta(seconds=4))
    assert len(deliveries(database, "command")) == 1
    replacement.transaction(
        replacement.process_updates,
        [
            update_message(106, now, "/buy"),
        ],
        now + timedelta(seconds=4),
    )
    assert any("Available read-only commands" in row.message for row in deliveries(database))
    for command in (
        "start",
        "help",
        "status",
        "market",
        "signals",
        "balance",
        "performance",
        "health",
        "report",
        "risk",
    ):
        assert command_text(database, owner, f"/{command}", now)
    assert database.scalar(select(func.count()).select_from(PaperLedger)) == 1
    assert database.scalar(select(func.count()).select_from(PaperOrder)) == 0
    assert database.scalar(select(TradingAccount.cash_balance)) == 10000


def test_session_digests_stale_close_report_and_holiday(database, bot):
    owner, state = bot
    agent = AgentState(
        user_id=owner,
        heartbeat=START,
        mode="running",
        config={
            "interval": "15m",
            "indexes": ["nifty"],
        },
        runtime={
            "session": "open",
            "state": "monitoring",
            "stream": "connected",
            "nse_windows": [[START.isoformat(), END.isoformat()]],
        },
    )
    database.add(agent)
    database.flush()
    project(database, state, START)
    assert next_update(agent, START) == START + timedelta(minutes=15)
    assert len(deliveries(database, "market_open")) == 1

    now = START + timedelta(minutes=30, seconds=16)
    agent.heartbeat = now
    agent.runtime = {
        **agent.runtime,
        "candle_statuses": {
            "nifty": {
                "close": "12345",
                "completed": (START + timedelta(minutes=15)).isoformat(),
                "freshness": "latest_completed",
            }
        },
    }
    project(database, state, now)
    project(database, state, now)
    (row,) = deliveries(database, "market_update")
    assert "09:45 IST" in row.message and "delayed" in row.message
    assert row.expires_at == START + timedelta(minutes=45)

    agent.heartbeat = END
    agent.runtime = {**agent.runtime, "session": "closed"}
    record(
        database,
        owner,
        "report",
        START.date().isoformat(),
        {
            "cycles": 2,
            "available": 1,
            "candidates": 1,
            "abstentions": 0,
        },
    )
    database.execute(
        update(AgentRecord)
        .where(AgentRecord.kind == "report")
        .values(
            created_at=END,
        )
    )
    project(database, state, END)
    assert next_update(agent, END) is None
    assert len(deliveries(database, "market_close")) == 1
    assert len(deliveries(database, "report")) == 1

    holiday = START + timedelta(days=1, minutes=30)
    agent.heartbeat = holiday
    agent.runtime = {**agent.runtime, "session": "no_session", "nse_windows": []}
    project(database, state, holiday)
    assert next_update(agent, holiday) is None
    assert len(deliveries(database, "market_update")) == 1


def test_signal_outcomes_and_health_transitions(database, bot):
    owner, state = bot
    agent = AgentState(
        user_id=owner,
        heartbeat=START,
        mode="running",
        config={
            "interval": "15m",
            "indexes": ["nifty"],
        },
        runtime={
            "session": "open",
            "state": "data_unavailable",
            "stream": "disconnected",
            "nse_windows": [[START.isoformat(), END.isoformat()]],
        },
    )
    database.add(agent)
    database.flush()
    project(database, state, START)
    assert len(deliveries(database, "health")) == 1
    record(
        database,
        owner,
        "signal",
        "phase10-fixture",
        {
            "index": "nifty",
            "strategy": "ema",
            "interval": "15m",
            "candle": START.isoformat(),
            "direction": "bullish",
            "close": "100",
            "session_end": END.isoformat(),
            "minute_outcomes": {
                "15": {"direction": "up", "points": "3"},
                "45": {"direction": "down", "points": "-1"},
            },
        },
    )
    database.execute(
        update(AgentRecord)
        .where(AgentRecord.kind == "signal")
        .values(
            created_at=START + timedelta(minutes=15),
        )
    )
    now = START + timedelta(minutes=29)
    agent.heartbeat = now
    agent.runtime = {**agent.runtime, "state": "monitoring", "stream": "connected"}
    project(database, state, now)
    assert len(deliveries(database, "signal")) == 1
    assert len(deliveries(database, "health")) == 2
    assert not deliveries(database, "outcome")
    agent.heartbeat = now = START + timedelta(minutes=30)
    project(database, state, now)
    assert "3 index points" in deliveries(database, "outcome")[0].message
    agent.heartbeat = now = START + timedelta(minutes=60)
    project(database, state, now)
    assert {row.event_key for row in deliveries(database, "outcome")} == {
        "outcome:15:phase10-fixture",
        "outcome:45:phase10-fixture",
    }


def test_retry_lease_duplicate_suppression_and_restart(database, bot):
    owner, state = bot
    now = datetime.now(UTC)
    item = enqueue(database, owner, "test:event", "test", "Fixture", now)
    assert enqueue(database, owner, "test:event", "test", "Duplicate", now) is None
    assert claim(database, state, now) == (item, "Fixture")
    assert claim(database, state, now + timedelta(seconds=59)) is None
    now += timedelta(seconds=60)
    assert claim(database, state, now) == (item, "Fixture")
    finish(database, state, item, now, TelegramError("rate_limited", 90))
    assert claim(database, state, now + timedelta(seconds=89)) is None
    now += timedelta(seconds=90)
    while True:
        assert claim(database, state, now) == (item, "Fixture")
        finish(database, state, item, now, TelegramError("network_error"))
        row = database.get(TelegramDelivery, item)
        if row.status == "failed":
            break
        assert row.available_at > now
        now = row.available_at
    assert row.attempts == MAX_ATTEMPTS
    assert row.error == "network_error"


def test_authenticated_csrf_test_notification(api, database):
    client, _ = api
    assert client.get("/api/v1/agent/telegram").status_code == 401
    client, headers = auth(api)
    path = "/api/v1/agent/telegram"
    assert client.get(path).json()["enabled"] is False
    assert client.post(path + "/test").status_code == 403
    assert client.post(path + "/test", headers=headers).status_code == 409
    client.app.state.settings.telegram_enabled = True
    try:
        assert client.post(path + "/test", headers=headers).status_code == 202
        assert client.post(path + "/test", headers=headers).status_code == 429
        status = client.get(path).json()
        assert status["history"][0]["status"] == "pending"
        assert status["sent"] == 0 and status["health"] == "waiting_for_worker"
        assert "message" not in status["history"][0]
    finally:
        client.app.state.settings.telegram_enabled = False


def test_delivery_failure_does_not_interrupt_agent_or_change_paper(api, database, bot):
    from app.agent.service import Configuration
    from tests.test_agent import START as SESSION_OPEN
    from tests.test_agent import STEP, worker_for

    owner, _ = bot
    client, headers = auth(api)
    config = Configuration(indexes=["nifty"]).model_dump()
    configured = client.put("/api/v1/agent/configuration", json=config, headers=headers)
    assert configured.status_code == 200
    assert client.post("/api/v1/agent/control/start", headers=headers).status_code == 200
    research = worker_for(client)
    research.tick((SESSION_OPEN + STEP * 2).astimezone(UTC))

    now = datetime.now(UTC)
    worker = TelegramWorker(database.bind, None, CHAT)
    assert worker.initialize("test")
    assert not worker.initialize("different-destination")
    item = worker.transaction(
        lambda db, state: enqueue(db, owner, "test:isolation", "test", "Test", now)
    )
    assert worker.transaction(claim, now)[0] == item
    worker.transaction(finish, item, now, TelegramError("network_error"))
    research.tick((SESSION_OPEN + STEP * 3).astimezone(UTC))

    state = database.get(AgentState, owner)
    assert state.runtime["freshness"] == "latest_completed"
    assert state.heartbeat == SESSION_OPEN + STEP * 3
    assert database.scalar(select(func.count()).select_from(PaperLedger)) == 1
    assert database.scalar(select(func.count()).select_from(PaperOrder)) == 0
    assert database.scalar(select(TradingAccount.cash_balance)) == 10000
