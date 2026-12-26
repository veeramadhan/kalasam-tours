from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import func, select, text

from app.agent.service import AgentWorker, outcome, records, schedule
from app.brokers.base import IST, Candle, ProviderError
from app.market_data.candles import CandleService
from app.models import AgentRecord, AgentState, PaperLedger, PaperOrder, ResearchJob, TradingAccount
from app.research.jobs import AUTOMATED_SYNC, WORKER_LOCK, ResearchWorker, enqueue
from tests.test_analyst import auth

BASE = "/api/v1/agent"
START = datetime(2026, 11, 24, 9, 15, tzinfo=IST)
PRIOR_SESSION = START - timedelta(days=2)
STEP = timedelta(minutes=15)


def candle(start, price):
    return Candle(
        observed_at=start, received_at=start + STEP, open=price, close=price, high=price, low=price
    )


def test_schedule_checks_calendar_and_slot():
    assert schedule(START, [], STEP, 15) == ("closed", None, None)
    windows = [(START, START + STEP * 8)]
    assert schedule(START - STEP, windows, STEP, 15) == ("waiting", START, START)
    assert schedule(START + STEP * 2, windows, STEP, 15) == (
        "open",
        START + STEP * 3,
        START + STEP,
    )


def test_outcomes_require_all_contiguous_candles():
    bars = [candle(START, 100), candle(START + STEP, 99), candle(START + STEP * 2, 95)]
    assert outcome(bars, START, STEP, 2, Decimal(100))["points"] == "-5"
    assert outcome(bars[::2], START, STEP, 2, Decimal(100)) is None


def test_agent_auth_csrf_control_and_paper_isolation(api, database):
    client, _ = api
    assert client.get(BASE + "/status").status_code == 401
    client, headers = auth(api)
    assert client.post(BASE + "/control/start").status_code == 403
    assert client.post(BASE + "/control/start", headers=headers).json()["state"] == "starting"
    assert client.put(BASE + "/configuration", headers=headers, json={}).status_code == 409
    assert client.post(BASE + "/control/pause", headers=headers).json()["state"] == "paused"
    assert (
        client.put(
            BASE + "/configuration",
            headers=headers,
            json={
                "indexes": ["bank-nifty"],
                "interval": "5m",
            },
        ).status_code
        == 200
    )
    checks = client.get(BASE + "/permission").json()
    assert checks["eligible"] is False
    assert checks["checks"]["automatic_entries"] == "disabled"
    assert checks["checks"]["executable_depth"] == "unverified_depth"
    assert client.post(BASE + "/control/stop", headers=headers).json()["state"] == "disabled"
    assert database.scalar(select(func.count(PaperLedger.id))) == 1
    assert database.scalar(select(func.count(PaperOrder.id))) == 0
    assert database.scalar(select(TradingAccount.cash_balance)) == Decimal(10000)


class Provider:
    source = "upstox"
    error = None
    open = False

    def session_windows(self, now, exchange):
        if self.error:
            raise ProviderError(self.error)
        for opened in (START, PRIOR_SESSION):
            if now.astimezone(IST).date() == opened.date():
                return [(opened, opened + STEP * 8)]
        return []

    def session(self, now, exchange):
        return self.open

    def candle_history(self, key, interval, start, end, expected_at):
        return [candle(START, 100), candle(START + STEP, 105), candle(START + STEP * 2, 104)]

    def quote(self, key):
        raise ProviderError("missing_data")

    def candle_intraday(self, key, interval, day, expected_at):
        return []


def worker_for(client, provider=None):
    state = client.app.state
    provider = provider or Provider()
    market = SimpleNamespace(
        provider=provider,
        candle_data=CandleService(provider),
        stream_status="disconnected",
        session=lambda *_: "open",
        instruments=lambda *_: SimpleNamespace(expiries=[], error=None),
    )
    return AgentWorker(state.engine, market, state.paper)


def test_restart_deduplication_outcomes_and_concurrent_scope(api, database):
    client, headers = auth(api)
    client.put(
        BASE + "/configuration",
        headers=headers,
        json={
            "indexes": ["nifty"],
            "strategies": ["opening-range"],
            "horizons": [1],
        },
    )
    client.post(BASE + "/control/start", headers=headers)
    worker = worker_for(client)
    now = (START + STEP * 2).astimezone(UTC)
    with worker.engine.begin() as lock:
        lock.execute(text("select pg_advisory_xact_lock(870108)"))
        worker.tick(now)
    assert database.scalar(select(func.count(AgentRecord.id))) == 2  # start and configuration
    worker.tick(now)
    worker_for(client).tick(now + timedelta(seconds=10))
    user = database.scalar(select(AgentState.user_id))
    row = database.scalar(records(user, "signal"))
    assert row and row.payload["eligible"] is False
    assert row.payload["rejection"] == "unverified_depth"
    assert (
        database.scalar(select(func.count()).select_from(records(user, "signal").subquery())) == 1
    )
    assert database.scalar(select(func.count()).select_from(records(user, "cycle").subquery())) == 1
    worker_for(client).tick(now + STEP)
    database.refresh(row)
    assert row.payload["outcomes"]["1"]["points"] == "-1"
    assert client.get(BASE + "/shadow").json()["outcomes"] == {"1:down": 1}
    feed = client.get(BASE + "/history/notification").json()
    assert sum(item["payload"]["message"] == "Upstox streaming disconnected" for item in feed) == 1


def test_rate_limit_backoff_and_job_cancel(api, database):
    client, headers = auth(api)
    client.post(BASE + "/control/start", headers=headers)
    provider = Provider()
    worker = worker_for(client, provider)
    now = START.astimezone(UTC)
    worker.tick(now)
    job = client.get(BASE + "/history/job").json()[0]
    assert job["payload"]["state"] == "pending"
    url = BASE + "/jobs/" + job["id"] + "/cancel"
    assert client.post(url, headers=headers).json()["state"] == "cancelled"
    assert client.post(url, headers=headers).status_code == 409
    provider.error = "rate_limited"
    worker.tick(now + timedelta(seconds=1))
    worker.tick(now + timedelta(seconds=2))
    state = database.scalar(select(AgentState))
    assert state.runtime["error"] == "rate_limited"
    assert state.runtime["failures"] == 1
    assert state.runtime["freshness"] == "unavailable"


def test_history_sync_queue_is_scoped_and_cancelled_by_pause(api, database):
    client, headers = auth(api)
    client.put(
        BASE + "/configuration",
        headers=headers,
        json={
            "indexes": ["nifty"],
            "sync_history": True,
        },
    )
    client.post(BASE + "/control/start", headers=headers)
    worker = worker_for(client)
    now = START + STEP * 8 + timedelta(minutes=5)
    worker.tick(now.astimezone(UTC))
    worker.tick((now + timedelta(seconds=10)).astimezone(UTC))
    assert database.scalar(select(func.count(ResearchJob.id))) == 1
    synced = [
        item
        for item in client.get(BASE + "/history/job").json()
        if item["payload"]["task"] == "history_sync"
    ]
    assert len(synced) == 1 and synced[0]["payload"]["state"] == "queued"
    job = database.scalar(select(ResearchJob))
    assert job.kind == AUTOMATED_SYNC
    assert job.config == {
        "index": "nifty", "interval": "15m",
        "start": PRIOR_SESSION.date().isoformat(), "end": PRIOR_SESSION.date().isoformat(),
    }
    client.post(BASE + "/control/pause", headers=headers)
    database.refresh(job)
    assert job.cancel_requested
    ResearchWorker(worker.engine, worker.market.provider).run_once()
    database.refresh(job)
    assert job.status == "cancelled"
    linked = next(item for item in client.get(BASE + "/history/job").json()
                  if item["id"] == synced[0]["id"])
    assert linked["payload"]["state"] == "cancelled"


def test_owner_password_rotation_revokes_existing_sessions(api, database):
    from app.setup_user import rotate_password
    from tests.conftest import USERNAME

    client, _ = auth(api)
    assert client.get(BASE + "/status").status_code == 200
    rotate_password(database, USERNAME, "test-replacement-pass-31")
    assert client.get(BASE + "/status").status_code == 401
    assert database.scalar(select(func.count(PaperLedger.id))) == 1


def test_latest_completed_agent_candle_stays_current_until_next_boundary(api, database):
    client, headers = auth(api)
    client.put(BASE + "/configuration", headers=headers, json={"indexes": ["nifty"]})
    client.post(BASE + "/control/start", headers=headers)
    worker = worker_for(client)
    worker.tick((START + timedelta(minutes=25)).astimezone(UTC))
    runtime = database.scalar(select(AgentState)).runtime
    assert runtime["freshness"] == "latest_completed"
    assert datetime.fromisoformat(runtime["last_candle"]) == START
    assert not database.scalar(select(func.count()).select_from(PaperOrder))


def test_holiday_never_queues_automatic_sync(api, database):
    client, headers = auth(api)
    client.put(BASE + "/configuration", headers=headers, json={"sync_history": True})
    client.post(BASE + "/control/start", headers=headers)
    worker_for(client).tick((START + timedelta(days=1)).astimezone(UTC))
    state = database.scalar(select(AgentState))
    assert state.runtime["session"] == "no_session"
    assert database.scalar(select(func.count(ResearchJob.id))) == 0


def test_history_worker_requeues_on_open_and_recovers_orphan(api, database, monkeypatch):
    client, headers = auth(api)
    client.put(
        BASE + "/configuration", headers=headers, json={"indexes": ["nifty"], "sync_history": True}
    )
    client.post(BASE + "/control/start", headers=headers)
    provider = Provider()
    agent = worker_for(client, provider)
    agent.tick((START + STEP * 8 + timedelta(minutes=5)).astimezone(UTC))
    job = database.scalar(select(ResearchJob))
    calls = []

    def download(engine, adapter, window, checkpoint):
        calls.append(window.index)
        checkpoint(10)
        adapter.open = len(calls) == 1
        checkpoint(99)

    monkeypatch.setattr("app.research.jobs.download", download)
    research = ResearchWorker(agent.engine, provider)
    with agent.engine.begin() as lock:
        lock.execute(text("select pg_advisory_xact_lock(:key)"), {"key": WORKER_LOCK})
        assert research.run_once() is False
    provider.open = True
    assert research.run_once() is False
    assert calls == []
    provider.open = False
    assert research.run_once() is True
    database.refresh(job)
    assert job.status == "queued"
    job.status = "running"
    job.progress = 50
    database.commit()
    provider.open = False
    assert ResearchWorker(agent.engine, provider).run_once() is True
    database.refresh(job)
    assert job.status == "completed" and job.progress == 100
    assert calls == ["nifty", "nifty"]


def test_cancel_delegated_job_requires_csrf_and_preserves_manual_sync(api, database):
    client, headers = auth(api)
    client.put(
        BASE + "/configuration", headers=headers, json={"indexes": ["nifty"], "sync_history": True}
    )
    client.post(BASE + "/control/start", headers=headers)
    worker = worker_for(client)
    worker.tick((START + STEP * 8 + timedelta(minutes=5)).astimezone(UTC))
    delegated = database.scalar(select(ResearchJob))
    manual = enqueue(database, delegated.user_id, "sync", delegated.config)
    item = next(item for item in client.get(BASE + "/history/job").json()
                if item["payload"]["task"] == "history_sync")
    path = f"{BASE}/jobs/{item['id']}/cancel"
    assert client.post(path).status_code == 403
    denied = client.post(path, headers={**headers, "Origin": "https://untrusted.example"})
    assert denied.status_code == 403
    assert client.post(path, headers=headers).status_code == 200
    assert client.post(path, headers=headers).status_code == 409
    assert client.post(BASE + "/control/stop", headers=headers).status_code == 200
    database.refresh(delegated)
    database.refresh(manual)
    assert delegated.cancel_requested and not manual.cancel_requested


def test_missing_final_candle_does_not_duplicate_close_report(api, database):
    client, headers = auth(api)
    client.put(
        BASE + "/configuration", headers=headers, json={"indexes": ["nifty"], "sync_history": True}
    )
    client.post(BASE + "/control/start", headers=headers)
    closing = (START + STEP * 8).astimezone(UTC)
    worker_for(client).tick(closing + timedelta(seconds=10))
    user = database.scalar(select(AgentState.user_id))
    assert database.scalar(records(user, "report")) is None

    worker_for(client).tick(closing + timedelta(seconds=100))
    worker_for(client).tick(closing + timedelta(seconds=110))
    assert len(list(database.scalars(records(user, "report")))) == 1
    assert len(list(database.scalars(
        records(user, "notification").where(AgentRecord.key == f"report:{START.date()}")
    ))) == 1
    assert database.scalar(select(ResearchJob)).config["end"] == PRIOR_SESSION.date().isoformat()
