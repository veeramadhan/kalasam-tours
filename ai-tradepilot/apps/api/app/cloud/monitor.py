"""Read-only check for the independently scheduled GitHub Actions watchdog."""

import json
from datetime import UTC, datetime, timedelta
from os import environ

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.base import IST
from app.cloud.coverage import daily_coverage
from app.config import DatabaseSettings
from app.core.database import build_engine
from app.models import AgentState, TelegramDelivery
from app.services.health import schema_state

GRACE = timedelta(minutes=5)


def heartbeat_status(state, now):
    if state is None or state.mode != "running":
        return "agent_inactive"
    runtime = state.runtime
    day = now.astimezone(IST).date().isoformat()
    upcoming = runtime.get("next_task")
    if not state.heartbeat or not runtime.get("scheduled"):
        return "heartbeat_missing"
    if runtime.get("cloud_day") != day:
        return "ok" if upcoming and now < datetime.fromisoformat(upcoming) else "heartbeat_missing"
    if runtime.get("state") == "data_unavailable":
        return "market_data_unavailable"
    premarket = runtime.get("premarket", {})
    if runtime.get("session") == "waiting" and premarket.get("upstox", "ok") != "ok":
        return "premarket_upstox_unavailable"
    windows = runtime.get("nse_windows", [])
    if windows:
        report_due = max(datetime.fromisoformat(end) for _, end in windows) + GRACE
        if now >= report_due + GRACE and state.heartbeat < report_due:
            return "close_tick_missing"
    if not upcoming or now >= datetime.fromisoformat(upcoming) + GRACE:
        return "heartbeat_overdue"
    return "ok"


def close_delivery_status(db, state, now):
    windows = state.runtime.get("nse_windows", [])
    if not windows or state.runtime.get("cloud_day") != now.astimezone(IST).date().isoformat():
        return None
    close = max(datetime.fromisoformat(end) for _, end in windows)
    if now < close + 2 * GRACE:
        return None
    day = now.astimezone(IST).date()
    return db.scalar(
        select(TelegramDelivery.status).where(
            TelegramDelivery.user_id == state.user_id, TelegramDelivery.event_key == f"report:{day}"
        )
    ) or "missing"


def recent_deliveries(db, now):
    delivery = TelegramDelivery
    counts = db.execute(
        select(delivery.kind, delivery.status, delivery.error, func.count().label("count"))
        .where(delivery.updated_at >= now - timedelta(hours=1))
        .group_by(delivery.kind, delivery.status, delivery.error)
        .order_by(delivery.kind, delivery.status, delivery.error)
    ).mappings()
    return [dict(row) for row in counts]


def main():
    report_delivery = None
    telegram_status = None
    coverage = None
    try:
        settings = DatabaseSettings()
        if not settings.cloud:
            raise ValueError("Cloud configuration is required")
        engine = build_engine(settings)
        try:
            if schema_state(engine) != "ready":
                status = "schema_unavailable"
            else:
                with Session(engine) as db:
                    now = datetime.now(UTC)
                    state = db.scalar(select(AgentState))
                    status = heartbeat_status(state, now)
                    if state is not None:
                        coverage = daily_coverage(db, state.user_id, now)
                    if environ.get("REQUIRE_CLOSE_REPORT") == "true":
                        telegram_status = recent_deliveries(db, now)
                        if status == "ok":
                            report_delivery = close_delivery_status(db, state, now)
        finally:
            engine.dispose()
    except Exception:
        status = "monitor_unavailable"
    print(f"Cloud research heartbeat: {status}")
    if report_delivery is not None:
        print(f"Cloud daily report delivery: {report_delivery}")
    if telegram_status is not None:
        print(json.dumps({"recent_outbox": telegram_status}))
    if coverage is not None:
        print(json.dumps({"daily_coverage": coverage}))
    return int(status != "ok" or report_delivery not in {None, "sent"})


if __name__ == "__main__":
    raise SystemExit(main())
