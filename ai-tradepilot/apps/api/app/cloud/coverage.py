"""Verified research and notification coverage from durable records."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent.service import candle_key, records
from app.brokers.base import INDEX_KEYS, IST
from app.config import DatabaseSettings
from app.core.database import build_engine
from app.market_data.candles import candle_slots
from app.models import AgentRecord, ResearchSession, TelegramDelivery, User
from app.services.health import schema_state_on_connection

STEP = timedelta(minutes=15)
FRESHNESS = timedelta(minutes=2)
REPORT_DELAY = timedelta(minutes=5)
NOTICE_GRACE = timedelta(minutes=5)


def schedule_events(windows):
    """Use UTC instants for equivalent legacy and current event keys."""
    for start, end in windows:
        yield "open", start
        yield from (("routine", due) for due in candle_slots([(start, end)], STEP).values())
        yield "close", end
    if windows:
        yield "report", max(end for _, end in windows) + REPORT_DELAY


def event_due(kind, due, day):
    return (kind, day.isoformat()) if kind == "report" else (kind, due.astimezone(UTC).isoformat())


def normalize_event_key(key):
    kind, _, value = key.partition(":")
    if kind in {"open", "close", "routine"}:
        try:
            return kind, datetime.fromisoformat(value).astimezone(UTC).isoformat()
        except ValueError:
            return kind, value
    return kind, value


def slot_rows(db, owner, day):
    return {
        row.key: row
        for row in db.scalars(
            records(owner, "cloud-slot").where(AgentRecord.key.startswith(day.isoformat()))
        )
    }


def slot_state(row):
    if row is None:
        return "unclaimed"
    payload = row.payload
    if payload["state"] == "missing":
        return "missing"
    if payload.get("recovered_at"):
        return "recovered"
    on_time = payload.get("on_time")
    if on_time is None:
        on_time = payload["state"] == "timely" or (
            payload["state"] == "closed" and payload.get("processed_at") and payload.get("due")
            and datetime.fromisoformat(payload["processed_at"]) - datetime.fromisoformat(
                payload["due"]
            ) <= FRESHNESS
        )
    return "on_time" if on_time else "late"


def research_counts(slots, claimed, now=None):
    states = [
        slot_state(claimed.get(candle_key(start, index, "15m")))
        for start, due in slots.items()
        if now is None or due + FRESHNESS <= now
        for index in INDEX_KEYS
    ]
    return {
        "expected": len(states),
        "completed": sum(state in {"on_time", "late", "recovered"} for state in states),
        "on_time": states.count("on_time"),
        "late": states.count("late"),
        "missed": states.count("missing") + states.count("unclaimed"),
        "recovered": states.count("recovered"),
    }


def scheduled_deliveries(db, owner, day):
    key = TelegramDelivery.event_key
    day_key = day.isoformat()
    # A row can use UTC or IST in its key. Plan windows start after midnight UTC for NSE.
    matches = [key.startswith(f"{kind}:{day_key}") for kind in ("routine", "open", "close")]
    return list(db.scalars(
        select(TelegramDelivery).where(
            TelegramDelivery.user_id == owner,
            matches[0] | matches[1] | matches[2] | (key == f"report:{day_key}"),
        )
    ))


def daily_coverage(db, owner, now, *, day=None, detailed=False):
    day = day or now.astimezone(IST).date()
    calendar = db.get(ResearchSession, day)
    if calendar is None:
        return {"date": day.isoformat(), "calendar_verified": False}
    windows = [
        (datetime.fromisoformat(start), datetime.fromisoformat(end))
        for start, end in calendar.windows
    ]
    claimed = slot_rows(db, owner, day)
    slots = candle_slots(windows, STEP)
    research = research_counts(slots, claimed, now)
    research["session_total"] = len(slots) * len(INDEX_KEYS)
    deliveries = {}
    for row in scheduled_deliveries(db, owner, day):
        key = normalize_event_key(row.event_key)
        if key not in deliveries or row.status == "sent":
            deliveries[key] = row
    expected = list(schedule_events(windows))
    observations = []
    for kind, due in expected:
        event = deliveries.get(event_due(kind, due, day))
        delay = (
            max(0, round((event.delivered_at - due).total_seconds()))
            if event is not None and event.delivered_at else None
        )
        observations.append({
            "kind": kind, "due": due.isoformat(), "delay_seconds": delay,
            "status": event.status if event is not None else "missing",
            "queued_at": event.created_at.isoformat() if event is not None else None,
            "delivered_at": (
                event.delivered_at.isoformat() if event and event.delivered_at else None
            ),
            "attempts": event.attempts if event is not None else 0,
            "error": event.error if event is not None else None,
        })
    due_events = [
        entry for (_, due), entry in zip(expected, observations, strict=True)
        if due + NOTICE_GRACE <= now or entry["status"] == "sent"
    ]
    sent = sum(entry["status"] == "sent" for entry in due_events)
    delays = [
        entry["delay_seconds"] for entry in observations if entry["delay_seconds"] is not None
    ]
    result = {
        "date": day.isoformat(),
        "calendar_verified": True,
        "research": research,
        "telegram": {
            "expected": len(due_events),
            "session_total": len(expected),
            "sent": sent,
            "failed": sum(entry["status"] in {"failed", "expired"} for entry in due_events),
            "pending": sum(entry["status"] == "pending" for entry in due_events),
            "missing": sum(entry["status"] == "missing" for entry in due_events),
            "delayed": sum(delay > NOTICE_GRACE.total_seconds() for delay in delays),
            "max_delay_seconds": max(delays, default=None),
            "coverage_percent": round(100 * sent / len(due_events), 1) if due_events else None,
        },
    }
    if detailed:
        result["deliveries"] = observations
        result["slots"] = [
            {"due": due.isoformat(), "index": index, "state": slot_state(row),
             "processed_at": row.payload.get("processed_at") if row is not None else None}
            for start, due in slots.items()
            for index in INDEX_KEYS
            for row in [claimed.get(candle_key(start, index, "15m"))]
        ]
    return result


def main():
    parser = argparse.ArgumentParser(description="Read-only IST research and Telegram audit.")
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    try:
        settings = DatabaseSettings()
        if not settings.cloud or settings.postgres_sslmode != "verify-full":
            raise ValueError
        engine = build_engine(settings)
        try:
            with Session(engine) as db, db.begin():
                db.execute(text("SET TRANSACTION READ ONLY"))
                db.execute(text("SET LOCAL statement_timeout = '15s'"))
                if schema_state_on_connection(db.connection()) != "ready":
                    raise RuntimeError
                owner = db.scalar(select(User.id))
                if owner is None:
                    raise LookupError
                output = daily_coverage(db, owner, datetime.now(UTC), day=args.date, detailed=True)
        finally:
            engine.dispose()
    except Exception as error:
        print(json.dumps({"status": "audit_unavailable", "category": type(error).__name__}))
        return 1
    print(json.dumps(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
