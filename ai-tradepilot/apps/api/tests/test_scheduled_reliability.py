from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.agent.service import candle_key, records
from app.brokers.base import Candle, ProviderError
from app.cloud.coverage import daily_coverage
from app.cloud.monitor import heartbeat_status
from app.market_data.candles import CandleSnapshot
from app.models import AgentState, TelegramDelivery, TelegramState
from app.telegram.client import TelegramError
from app.telegram.outbox import claim, finish, project
from tests import test_scheduled_cloud

scheduled = test_scheduled_cloud.scheduled
START, END = test_scheduled_cloud.START, test_scheduled_cloud.END


def test_complete_session_with_skipped_dispatch_and_retry(scheduled):
    runner, clock, owner, db = scheduled
    start = START + timedelta(days=35)
    end = start + timedelta(minutes=375)
    runner.market.provider.session_windows = lambda *_: [(start, end)]

    def full_snapshot(*_):
        return CandleSnapshot([
            Candle(
                observed_at=start + timedelta(minutes=15 * n), received_at=clock.now,
                open=100 + n, close=100 + n, low=99 + n, high=101 + n,
            )
            for n in range(min(25, int((clock.now - start).total_seconds() // 900)))
        ], freshness="latest_completed")

    runner.market.candle_data.snapshot = full_snapshot
    state = TelegramState(id=1, started_at=start, destination="test")
    db.add(state)
    db.commit()

    def tick(now, *, limited=False):
        clock.now = now
        runner.run()
        db.expire_all()
        project(db, state, now, scheduled=True)
        project(db, state, now, scheduled=True)
        sent = []
        for seconds in range(8):
            at = now + timedelta(seconds=seconds)
            found = claim(db, state, at, cloud=True)
            if found is None:
                break
            identifier, body = found
            if limited:
                finish(db, state, identifier, at, TelegramError("rate_limited", retry_after=60))
                break
            finish(db, state, identifier, at)
            sent.append(body)
        db.commit()
        return sent

    assert not tick(start + timedelta(minutes=1), limited=True)
    for boundary in (1, 2, *range(4, 26)):
        now = start + timedelta(minutes=boundary * 15 + 1)
        messages = tick(now)
        if boundary < 25:
            assert heartbeat_status(db.get(AgentState, owner), now + timedelta(minutes=7)) == "ok"
        if boundary == 1:
            assert any("Delayed research notice" in body and "market opened" in body
                       for body in messages)
        if boundary == 4:
            assert any("Delayed research notice" in body and "NIFTY 50" in body
                       and "BANK NIFTY" in body for body in messages)
    assert any("Verified slots 50/50" in body for body in tick(end + timedelta(minutes=6)))
    assert not tick(end + timedelta(minutes=7))
    coverage = daily_coverage(db, owner, end + timedelta(minutes=12), detailed=True)
    assert coverage["research"] == {
        "expected": 50, "completed": 50, "on_time": 48, "late": 2, "missed": 0,
        "recovered": 0, "session_total": 50,
    }
    assert coverage["telegram"]["sent"] == 28
    assert coverage["telegram"]["coverage_percent"] == 100
    assert coverage["telegram"]["delayed"] == 2
    assert len(list(db.scalars(records(owner, "cycle")))) == 50
    notifications = list(db.scalars(select(TelegramDelivery).where(
        TelegramDelivery.kind == "market_update",
    )))
    assert len(notifications) == 25


def test_temporarily_missing_candles_recover_in_place(scheduled):
    runner, clock, owner, db = scheduled
    snapshot = runner.market.candle_data.snapshot
    clock.now = START + timedelta(minutes=18)
    runner.market.candle_data.snapshot = lambda *_: CandleSnapshot([], error="disconnected")
    assert runner.run()["missed"] == 2
    assert daily_coverage(db, owner, clock.now)["research"]["missed"] == 2
    runner.market.candle_data.snapshot = snapshot
    clock.now += timedelta(minutes=1)
    assert runner.run()["recovered"] == 2
    db.expire_all()
    slots = list(db.scalars(records(owner, "cloud-slot")))
    assert len(slots) == 2 and all(slot.payload["recovered_at"] for slot in slots)
    cycles = list(db.scalars(records(owner, "cycle")))
    assert len(cycles) == 2 and all(row.payload["available"] for row in cycles)
    assert all(not row.payload["signal_eligible"] for row in cycles)
    assert not list(db.scalars(records(owner, "signal")))
    assert runner.run()["processed"] == 0


def test_prior_day_reconciliation_uses_candle_date(scheduled):
    runner, clock, owner, db = scheduled
    clock.now = END + timedelta(days=1)
    assert runner.run(day_override=START.date())["processed"] == 20
    assert len(list(db.scalars(records(owner, "cycle")))) == 20
    assert all(row.payload["available"] for row in db.scalars(records(owner, "cycle")))
    assert not list(db.scalars(records(owner, "signal")))


@pytest.mark.parametrize("failure", ["provider", "database", "process"])
def test_interrupted_run_can_resume_without_partial_claims(scheduled, monkeypatch, failure):
    runner, clock, owner, db = scheduled
    evaluate = runner.evaluate

    class ProcessStopped(BaseException):
        pass

    problem = {
        "provider": ProviderError("disconnected"),
        "database": OperationalError("fixture", (), Exception("synthetic")),
        "process": ProcessStopped(),
    }[failure]
    calls = 0

    def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise problem
        return evaluate(*args, **kwargs)

    monkeypatch.setattr(runner, "evaluate", interrupted)
    if failure == "provider":
        assert runner.run()["status"] == "provider_error"
        db.expire_all()
        assert db.get(AgentState, owner).runtime["recovery_days"] == [START.date().isoformat()]
    else:
        with pytest.raises(type(problem)):
            runner.run()
    assert not list(db.scalars(records(owner, "cloud-slot")))
    monkeypatch.setattr(runner, "evaluate", evaluate)
    clock.now += timedelta(minutes=5)
    assert runner.run()["processed"] == 4
    assert runner.run()["processed"] == 0
    assert len(list(db.scalars(records(owner, "cloud-slot")))) == 4
    assert not list(db.scalars(records(owner, "signal")))


def test_non_session_is_verified_and_queues_no_market_events(scheduled):
    runner, clock, owner, db = scheduled
    clock.now = START - timedelta(days=1)
    assert runner.run()["status"] == "skipped"
    db.add(state := TelegramState(id=1, started_at=clock.now, destination="test"))
    db.flush()
    db.expire(db.get(AgentState, owner))
    project(db, state, clock.now, scheduled=True)
    coverage = daily_coverage(db, owner, clock.now)
    assert coverage["calendar_verified"]
    assert coverage["research"]["session_total"] == 0
    assert coverage["telegram"]["coverage_percent"] is None
    assert not list(db.scalars(select(TelegramDelivery)))


def test_expired_cloud_signal_is_not_projected_or_delivered(scheduled):
    from app.agent.service import record
    from app.telegram.outbox import enqueue

    _, _, owner, db = scheduled
    now = datetime.now(UTC)
    state = TelegramState(id=1, started_at=now - timedelta(minutes=20), destination="test")
    db.add(state)
    agent = db.get(AgentState, owner)
    agent.runtime = {"scheduled": True, "next_task": (now + timedelta(minutes=1)).isoformat()}
    candle = now - timedelta(minutes=25)
    key = candle_key(candle, "nifty", "15m")
    record(db, owner, "signal", key, {
        "candle": candle.isoformat(), "index": "nifty", "interval": "15m",
        "close": "100", "strategy": "ema", "direction": "bullish",
    })
    identifier = enqueue(db, owner, "signal:legacy", "signal", "stale", now)
    project(db, state, now, scheduled=True)
    assert claim(db, state, now, cloud=True) is None
    assert db.get(TelegramDelivery, identifier).status == "expired"
    assert len(list(db.scalars(select(TelegramDelivery)))) == 1



def test_cron_installation_is_inactive_and_recovery_budget_is_durable(scheduled):
    runner, _, _, _ = scheduled
    installer = (
        Path(__file__).resolve().parents[3] / "infrastructure/cloud/supabase-cron.sql"
    ).read_text().split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    extensions = """
        CREATE SCHEMA vault;
        CREATE TABLE vault.decrypted_secrets (name text, decrypted_secret text);
        INSERT INTO vault.decrypted_secrets VALUES
            ('tradepilot_github_actions_dispatch_token', 'synthetic-fixture');
        CREATE SCHEMA extensions;
        CREATE TYPE extensions.request_header AS (key text, value text);
        CREATE TYPE extensions.http_request AS (
            method text, uri text, headers extensions.request_header[], mime text, content text
        );
        CREATE FUNCTION extensions.http_header(text, text) RETURNS extensions.request_header
            LANGUAGE sql AS 'SELECT ROW($1,$2)::extensions.request_header';
        CREATE FUNCTION extensions.http(extensions.http_request)
            RETURNS TABLE(status integer, content text)
            LANGUAGE sql AS $mock$
            SELECT CASE WHEN ($1).content::jsonb #>> '{inputs,scheduled_tick}' IS NULL
                        THEN 400 ELSE 200 END, '{"workflow_run_id": 12345}'::text
            $mock$;
        CREATE SCHEMA cron;
        CREATE TABLE cron.job (
            jobid bigint GENERATED ALWAYS AS IDENTITY,
            jobname text, schedule text, command text, username text DEFAULT current_user,
            active boolean DEFAULT true
        );
        CREATE FUNCTION cron.schedule(text, text, text) RETURNS bigint
            LANGUAGE sql AS 'INSERT INTO cron.job(jobname,schedule,command)
                             VALUES ($1,$2,$3) RETURNING jobid';
        CREATE FUNCTION cron.alter_job(job_id bigint, active boolean) RETURNS void
            LANGUAGE sql AS 'UPDATE cron.job SET active=$2 WHERE jobid=$1';
    """
    with runner.engine.connect() as connection, connection.begin() as transaction:
        connection.exec_driver_sql(extensions)
        connection.exec_driver_sql(installer)
        connection.exec_driver_sql(installer)
        assert connection.scalar(text("SELECT count(*) FROM cron.job WHERE NOT active")) == 6
        connection.exec_driver_sql("SELECT tradepilot_scheduler.dispatch_research(false)")
        connection.exec_driver_sql("SELECT tradepilot_scheduler.dispatch_research(false)")
        assert connection.scalar(text(
            "SELECT count(*) FROM tradepilot_scheduler.dispatch_log "
            "WHERE http_status = 200 AND github_run_id = 12345"
        )) == 1
        connection.exec_driver_sql("""
            UPDATE agent_state SET heartbeat = now(), runtime = jsonb_build_object(
                'cloud_day', (now() AT TIME ZONE 'Asia/Kolkata')::date::text, 'state', 'monitoring'
            )
        """)
        connection.exec_driver_sql("SELECT tradepilot_scheduler.dispatch_research(true)")
        assert connection.scalar(text(
            "SELECT count(*) FROM tradepilot_scheduler.dispatch_log WHERE recovery"
        )) == 0
        connection.exec_driver_sql("""
            UPDATE agent_state SET runtime = runtime || '{"state":"data_unavailable"}'::jsonb;
            INSERT INTO tradepilot_scheduler.dispatch_log(tick, recovery)
            SELECT date_trunc('day', now(), 'Asia/Kolkata') + n * interval '1 hour', true
            FROM generate_series(1, 3) n
        """)
        connection.exec_driver_sql("SELECT tradepilot_scheduler.dispatch_research(true)")
        assert connection.scalar(text(
            "SELECT count(*) FROM tradepilot_scheduler.dispatch_log WHERE recovery"
        )) == 3
        transaction.rollback()


def test_verified_pair_can_be_reported_when_earlier_analysis_prefix_is_missing(scheduled):
    runner, clock, owner, db = scheduled
    start = START + timedelta(days=37)
    clock.now = start + timedelta(minutes=33)
    runner.market.provider.session_windows = lambda *_: [(start, start + timedelta(hours=2))]
    snapshot = CandleSnapshot([
        Candle(
            observed_at=start + timedelta(minutes=15), received_at=clock.now,
            open=100, close=101, low=99, high=102,
        )
    ], freshness="latest_completed")
    runner.market.candle_data.snapshot = lambda *_: snapshot
    assert runner.run()["missed"] == 4
    db.add(state := TelegramState(id=1, started_at=start, destination="test"))
    db.flush()
    db.expire(db.get(AgentState, owner))
    project(db, state, clock.now, scheduled=True)
    updates = list(db.scalars(select(TelegramDelivery).where(
        TelegramDelivery.kind == "market_update",
    )))
    assert len(updates) == 1
    assert "NIFTY 50" in updates[0].message and "BANK NIFTY" in updates[0].message
    assert not list(db.scalars(records(owner, "signal")))
