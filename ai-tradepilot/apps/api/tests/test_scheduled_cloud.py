import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.agent.service import Configuration, candle_key, record, records, scheduled_health
from app.brokers.base import INDEX_KEYS, IST, Candle, ProviderError, Quote
from app.cloud import telegram
from app.cloud.monitor import close_delivery_status, heartbeat_status
from app.cloud.research import LOCK, ScheduledResearch
from app.cloud.storage import retention_report, usage
from app.config import Settings
from app.core.cache import PostgresLoginLimiter
from app.core.exceptions import ApiError
from app.main import create_app
from app.market_data.candles import CandleSnapshot
from app.market_data.service import MarketService
from app.market_data.storage import MarketStorage
from app.models import (
    AgentRecord,
    AgentState,
    CloudEvidence,
    CloudLoginWindow,
    Instrument,
    MarketObservation,
    PaperFill,
    PaperOrder,
    TelegramDelivery,
    TelegramState,
    TradingAccount,
    User,
)
from app.telegram.client import TelegramError
from app.telegram.outbox import claim, enqueue, project

START = datetime(2025, 6, 2, 9, 15, tzinfo=IST)
END = START + timedelta(minutes=150)


@pytest.fixture
def scheduled(migrated_db, database):
    _, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    database.add(
        AgentState(user_id=owner, mode="running", config=Configuration().model_dump(), runtime={})
    )
    for key in INDEX_KEYS.values():
        if not database.scalar(select(Instrument.id).where(Instrument.provider_key == key)):
            database.add(Instrument(symbol=key, provider_key=key, exchange="NSE"))
    database.commit()
    time = SimpleNamespace(now=START + timedelta(minutes=31))
    provider = SimpleNamespace(
        source="upstox",
        session_windows=lambda now, _: [(START, END)] if now.date() == START.date() else [],
    )
    market = MarketService(provider, MarketStorage(engine), 120, cloud=True)

    def snapshot(*_):
        bars = [
            Candle(
                observed_at=START + timedelta(minutes=15 * n),
                received_at=time.now,
                open=100 + n,
                close=100 + n,
                low=99 + n,
                high=101 + n,
            )
            for n in range(10)
            if START + timedelta(minutes=15 * (n + 1)) <= time.now
        ]
        return CandleSnapshot(bars, freshness="latest_completed")

    market.candle_data.snapshot = snapshot
    return ScheduledResearch(engine, market, clock=lambda: time.now), time, owner, database


def test_scheduled_late_claims_replay_and_legacy_outcomes(scheduled):
    runner, time, owner, db = scheduled
    record(
        db,
        owner,
        "signal",
        f"{START.isoformat()}:legacy",
        {
            "index": "nifty",
            "interval": "1h",
            "strategy": "ema",
            "candle": START.isoformat(),
            "close": "100",
            "outcomes": {},
            "horizons": [1, 3],
        },
    )
    db.commit()
    first = runner.run()
    assert first["status"] == "ok"
    assert (first["processed"], first["late"]) == (4, 2)
    assert runner.run()["processed"] == 0
    assert db.scalar(select(func.count()).select_from(CloudEvidence)) > 0
    time.now = END + timedelta(minutes=3)
    result = runner.run()
    assert result["processed"] == 16
    assert result["late"] == 14
    signal = db.scalar(records(owner, "signal"))
    assert {key: value["points"] for key, value in signal.payload["minute_outcomes"].items()} == {
        "15": "4",
        "45": "6",
    }
    assert signal.payload["outcomes"]["1"]["points"] == "7"
    assert db.scalar(records(owner, "report")).payload["cycles"] == 20
    assert db.scalar(select(func.count()).select_from(PaperOrder)) == 0
    assert db.scalar(select(func.count()).select_from(PaperFill)) == 0
    assert db.scalar(select(TradingAccount.cash_balance)) == Decimal("10000")
    assert db.scalar(select(func.count()).select_from(CloudEvidence)) > 0


def test_missed_slots_and_provider_authentication_failure(scheduled):
    runner, time, owner, db = scheduled
    runner.market.candle_data.snapshot = lambda *_: CandleSnapshot([], error="disconnected")
    pending = runner.run()
    assert (pending["processed"], pending["missed"]) == (2, 2)
    time.now += timedelta(minutes=2)
    exhausted = runner.run()
    assert exhausted["missed"] == 2
    assert (
        db.scalar(
            records(owner, "cloud-slot").where(
                AgentRecord.key == candle_key(START + timedelta(minutes=15), "nifty", "15m"),
            )
        ).payload["state"]
        == "missing"
    )

    def auth(*_):
        raise ProviderError("authentication_failed")

    runner.market.provider.session_windows = auth
    failure = runner.run()
    assert failure["error"] == "authentication_failed"
    db.expire_all()
    assert scheduled_health(db.get(AgentState, owner), time.now) == "market_data_unavailable"
    assert not list(db.scalars(records(owner, "signal")))


def test_database_lock_prevents_overlapping_cycle(scheduled):
    runner, _, _, _ = scheduled
    with runner.engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK})
        assert runner.run() == {"status": "busy"}
    assert runner.run()["processed"] == 4


def test_cloud_api_boots_without_workers_or_ollama(migrated_db, database, monkeypatch):
    settings, _, _ = migrated_db
    settings = settings.model_copy(
        update={
            "runtime_mode": "scheduled-cloud",
            "cloud_api_enabled": True,
            "market_provider": "upstox",
        }
    )

    def unexpected(*_, **__):
        pytest.fail("continuous worker or Ollama was constructed")

    for name in ("Ollama", "MarketStream", "AgentWorker", "PaperMonitor", "ResearchWorker"):
        monkeypatch.setattr(f"app.main.{name}", unexpected)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health/ready").json()["checks"]["login_limiter"] == "ready"
        assert client.post("/api/v1/paper/orders", json={}).status_code == 403
        assert client.post("/api/v1/research/history/sync", json={}).status_code == 403
        assert client.get("/api/v1/accounts/paper/summary").status_code == 401
        response = client.post("/api/v1/auth/login", json={"username": "x", "password": "x"})
        assert response.status_code in (403, 422)
    with TestClient(create_app(settings.model_copy(update={"cloud_api_enabled": False}))) as client:
        assert client.post("/api/v1/auth/login", json={}).status_code == 403


def test_shared_throttling_and_fail_closed(migrated_db, database):
    settings, engine, _ = migrated_db
    settings = settings.model_copy(update={"login_attempts": 2})
    window = database.get(CloudLoginWindow, 1, with_for_update=True)
    if window:
        window.started_at = datetime.now(UTC) - timedelta(hours=1)
        database.commit()

    def attempt():
        try:
            PostgresLoginLimiter(engine).check(settings, "same-remote-addr")
        except ApiError as error:
            return error.code
        return "allowed"

    with ThreadPoolExecutor(max_workers=6) as subjects:
        outcomes = list(subjects.map(lambda _: attempt(), range(6)))
    assert outcomes.count("allowed") == 2
    assert outcomes.count("login_rate_limited") == 4


def test_cloud_rest_quote_reads_without_observation_writes(migrated_db, database):
    _, engine, _ = migrated_db
    now = datetime.now(UTC)
    quotes = iter(
        [
            Quote(instrument_key=INDEX_KEYS["nifty"], price=100, observed_at=now, received_at=now),
            Quote(instrument_key=INDEX_KEYS["nifty"], price=100, observed_at=None, received_at=now),
        ]
    )
    provider = SimpleNamespace(
        source="upstox",
        session=lambda *_: True,
        quote=lambda _: next(quotes),
        instruments=lambda: [],
    )
    market = MarketService(provider, MarketStorage(engine), 120, cloud=True)
    market.stream_status = "connected"
    market.candle_data.snapshot = lambda *_: CandleSnapshot()
    before = database.scalar(select(func.count()).select_from(MarketObservation))
    assert market.overview("nifty", "15m", now).quote_quality == "fresh"
    assert market.overview("nifty", "15m", now).quote_quality == "missing_timestamp"
    market.accept_stream_quotes([])
    assert database.scalar(select(func.count()).select_from(MarketObservation)) == before


def test_storage_thresholds_and_read_only_report(scheduled):
    _, _, _, db = scheduled
    for size, level in [(249_999_999, "ok"), (250_000_000, "warning"), (300_000_000, "limit")]:
        assert usage(SimpleNamespace(scalar=lambda _: size))["level"] == level
    assert not usage(SimpleNamespace(scalar=lambda _: 300_000_000))["large_imports_allowed"]
    report = retention_report(db, datetime.now(UTC))
    assert report["dry_run"]
    assert report["relations"]


def test_bounded_telegram_projects_open_and_records_retry(scheduled, monkeypatch):
    runner, _, owner, db = scheduled
    now = datetime.now(UTC)
    state = db.get(AgentState, owner)
    state.runtime = {
        "scheduled": True,
        "nse_windows": [
            [(now - timedelta(minutes=1)).isoformat(), (now + timedelta(minutes=30)).isoformat()]
        ],
        "next_task": (now + timedelta(minutes=15)).isoformat(),
    }
    from hashlib import sha256

    db.add(
        TelegramState(
            id=1, started_at=now - timedelta(minutes=5), destination=sha256(b"123:456").hexdigest()
        )
    )
    db.commit()

    class FailingClient:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def send(self, _):
            raise TelegramError("rate_limited", retry_after=20)

    monkeypatch.setattr(telegram, "TelegramClient", FailingClient)
    settings = Settings(
        environment="test",
        postgres_password="test-only-phase11b-value",
        telegram_bot_token="123:testing",
        telegram_chat_id="456",
    )
    result = asyncio.run(telegram.deliver(runner.engine, settings))
    assert result["attempts"] == 1
    row = db.scalar(select(TelegramDelivery).where(TelegramDelivery.kind == "market_open"))
    assert row.status == "pending" and row.error == "rate_limited"
    assert row.available_at > now + timedelta(seconds=10)


def test_cloud_premarket_health_and_open_are_idempotent(scheduled):
    runner, time, owner, db = scheduled
    checked = []
    runner.market.provider.quote = checked.append
    runner.token_expires_on = START.date() + timedelta(days=3)
    time.now = START - timedelta(minutes=10)
    assert runner.run()["processed"] == 0
    assert checked == list(INDEX_KEYS.values())

    telegram_state = TelegramState(id=1, started_at=time.now, destination="test")
    db.add(telegram_state)
    db.commit()
    project(db, telegram_state, time.now, scheduled=True)
    db.commit()
    time.now = START
    assert runner.run()["processed"] == 0
    db.expire_all()
    assert heartbeat_status(db.get(AgentState, owner), START + timedelta(minutes=10)) == "ok"
    project(db, telegram_state, time.now, scheduled=True)
    project(db, telegram_state, time.now, scheduled=True)
    db.commit()
    keys = list(db.scalars(select(TelegramDelivery.event_key)))
    assert len(keys) == 3
    assert any(key.startswith("open:") for key in keys)
    assert any(key.startswith("pre-market:") for key in keys)
    assert any(key.startswith("upstox-expiry:") for key in keys)


def test_cloud_report_waits_five_minutes_and_monitor_detects_missing_tick(scheduled):
    runner, time, owner, db = scheduled
    time.now = END + timedelta(minutes=3)
    runner.run()
    report = db.scalar(records(owner, "report"))
    report.created_at = END
    telegram_state = TelegramState(id=1, started_at=START, destination="test")
    db.add(telegram_state)
    db.commit()

    project(db, telegram_state, time.now, scheduled=True)
    assert db.scalar(select(TelegramDelivery).where(TelegramDelivery.kind == "report")) is None
    time.now = END + timedelta(minutes=5)
    project(db, telegram_state, time.now, scheduled=True)
    project(db, telegram_state, time.now, scheduled=True)
    db.commit()
    assert db.scalar(select(func.count()).where(TelegramDelivery.kind == "report")) == 1
    assert heartbeat_status(
        db.get(AgentState, owner), END + timedelta(minutes=10)
    ) == "close_tick_missing"
    state = db.get(AgentState, owner)
    assert close_delivery_status(db, state, END + timedelta(minutes=9)) is None
    assert close_delivery_status(db, state, END + timedelta(minutes=10)) == "pending"
    delivery = db.scalar(select(TelegramDelivery).where(TelegramDelivery.kind == "report"))
    delivery.status = "sent"
    db.flush()
    assert close_delivery_status(db, state, END + timedelta(minutes=10)) == "sent"


def test_cloud_test_claim_is_isolated_and_ambiguous_send_is_not_retried(scheduled):
    _, _, owner, db = scheduled
    now = datetime.now(UTC)
    state = TelegramState(id=1, started_at=now, destination="test")
    db.add(state)
    routine = enqueue(db, owner, "regular", "market_update", "regular", now)
    test = enqueue(db, owner, "cloud-test:123", "test", "cloud test", now)
    assert claim(db, state, now, cloud=True, event_key="cloud-test:123") == (test, "cloud test")
    db.commit()

    assert claim(
        db, state, now + timedelta(minutes=2), cloud=True, event_key="cloud-test:123"
    ) is None
    assert db.get(TelegramDelivery, test).error == "delivery_unconfirmed"
    assert db.get(TelegramDelivery, routine).attempts == 0


def test_local_mode_starts_stream_and_continuous_workers(migrated_db, monkeypatch):
    settings, _, _ = migrated_db
    settings = settings.model_copy(
        update={
            "environment": "development",
            "market_provider": "upstox",
            "upstox_analytics_token": Settings(
                environment="test",
                postgres_password="test-only-phase11b-value",
                upstox_analytics_token="not-an-upstox-token",
            ).upstox_analytics_token,
        }
    )
    started = []

    def worker(name):
        return lambda *_: SimpleNamespace(
            thread=SimpleNamespace(start=lambda: started.append(name), join=lambda _: None),
            stop=SimpleNamespace(set=lambda: None),
        )

    for name in ("MarketStream", "AgentWorker", "PaperMonitor", "ResearchWorker"):
        monkeypatch.setattr(f"app.main.{name}", worker(name))
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health/ready").status_code == 200
    assert sorted(started) == ["AgentWorker", "MarketStream", "PaperMonitor", "ResearchWorker"]


def test_capture_stops_at_limit(scheduled, monkeypatch):
    runner, _, owner, db = scheduled
    runner.capture_quote = True
    monkeypatch.setattr("app.cloud.research.usage", lambda _: {"optional_capture_allowed": False})
    assert runner.run()["processed"] == 4
    assert all(
        "diagnostic_quote" not in row.payload
        for row in db.scalars(records(owner, "cloud-evidence"))
    )


def test_measure_full_session_storage_and_runtime(scheduled):
    from statistics import median
    from time import perf_counter

    runner, clock, _, db = scheduled
    end = START + 25 * timedelta(minutes=15)
    runner.market.provider.session_windows = lambda *_: [(START, end)]

    def snapshot(*_):
        # Five prior complete sessions of strategy warm-up and today's completed prefix.
        bars = []
        for offset in range(-5, 1):
            opening = START + timedelta(days=offset)
            for slot in range(25):
                stamp = opening + timedelta(minutes=15 * slot)
                if stamp + timedelta(minutes=15) <= clock.now:
                    bars.append(
                        Candle(
                            observed_at=stamp,
                            received_at=clock.now,
                            open=100 + slot,
                            high=102 + slot,
                            low=99 + slot,
                            close=101 + slot,
                            volume=1000 + slot,
                        )
                    )
        return CandleSnapshot(bars, freshness="latest_completed")

    runner.market.candle_data.snapshot = snapshot
    size_sql = text("SELECT pg_database_size(current_database())")
    before = db.scalar(size_sql)
    timings = []
    for slot in range(1, 26):
        clock.now = START + timedelta(minutes=15 * slot + 1)
        started = perf_counter()
        assert runner.run()["processed"] == 2
        timings.append(perf_counter() - started)
    delta = db.scalar(size_sql) - before
    print(
        f"Phase 11B synthetic full session: {delta} bytes; "
        f"median {median(timings):.3f}s, max {max(timings):.3f}s per cycle"
    )
    assert 0 <= delta < 950_000


def test_signal_is_only_created_for_current_slot_within_two_minutes(scheduled, monkeypatch):
    runner, clock, owner, db = scheduled
    state = db.get(AgentState, owner)
    state.config = Configuration(strategies=["ema"]).model_dump()
    db.commit()
    monkeypatch.setattr("app.agent.service.signal", lambda *_: (True, None))

    first = runner.run()
    assert first["late"] == 2
    signals = list(db.scalars(records(owner, "signal")))
    assert len(signals) == 2
    assert {row.payload["candle"] for row in signals} == {
        (START + timedelta(minutes=15)).isoformat()
    }
    clock.now = START + timedelta(minutes=47, seconds=1)
    assert runner.run()["late"] == 2
    assert len(list(db.scalars(records(owner, "signal")))) == 2


def test_cloud_auth_uses_secure_cookie_origin_and_csrf(migrated_db, database):
    settings, _, _ = migrated_db
    origin = "https://tradepilot.test"
    # The isolated database has no TLS. Simulate production cookie handling at the HTTP layer.
    settings = settings.model_copy(
        update={
            "runtime_mode": "scheduled-cloud",
            "cloud_api_enabled": True,
            "environment": "production",
            "frontend_origin": origin,
        }
    )
    with TestClient(create_app(settings), base_url=origin) as client:
        credentials = {"username": "test-owner", "password": "test-only-password-31"}
        rejected = client.post(
            "/api/v1/auth/login", headers={"Origin": "https://other.test"}, json=credentials
        )
        assert rejected.status_code == 403
        login = client.post("/api/v1/auth/login", headers={"Origin": origin}, json=credentials)
        assert login.status_code == 200
        cookie = login.headers["set-cookie"]
        assert "__Host-tradepilot_session=" in cookie
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=strict" in cookie
        assert client.get("/api/v1/accounts/paper/summary").json()["cash_balance"] == "10000.00"
        assert client.post("/api/v1/auth/logout", headers={"Origin": origin}).status_code == 403
        allowed = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
        assert client.post("/api/v1/paper/orders", headers=allowed, json={}).status_code == 403
        assert client.post("/api/v1/auth/logout", headers=allowed).status_code == 204
