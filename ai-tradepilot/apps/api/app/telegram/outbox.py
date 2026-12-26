from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.agent.service import candle_key, records, scheduled_health
from app.brokers.base import AUTH_ERRORS, INDEX_KEYS, IST, MINUTES
from app.cloud.coverage import (
    FRESHNESS,
    NOTICE_GRACE,
    REPORT_DELAY,
    event_due,
    normalize_event_key,
    schedule_events,
    scheduled_deliveries,
    slot_rows,
)
from app.market_data.candles import candle_slots
from app.models import (
    AgentRecord,
    AgentState,
    Instrument,
    MarketObservation,
    ResearchSession,
    TelegramDelivery,
    User,
)
from app.telegram.messages import LABELS, market_text, report_text, signal_text, stamp

CADENCE = timedelta(minutes=15)
GRACE = timedelta(seconds=90)
MAX_ATTEMPTS = 6
LEASE = timedelta(seconds=60)


def enqueue(db, owner, key, kind, message, now, *, expires=None):
    statement = (
        insert(TelegramDelivery)
        .values(
            user_id=owner,
            event_key=key,
            kind=kind,
            message=message[:4000],
            status="pending",
            attempts=0,
            available_at=now,
            expires_at=expires,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "event_key"])
    )
    return db.execute(statement.returning(TelegramDelivery.id)).scalar_one_or_none()


def session_windows(agent, now, *, scheduled=False):
    if not agent or (
        scheduled and (agent.mode != "running" or not agent.runtime.get("scheduled"))
    ) or (not scheduled and (not agent.heartbeat or now - agent.heartbeat >= GRACE)):
        return []
    today = now.astimezone(IST).date()
    return [
        (start, end)
        for raw in agent.runtime.get("nse_windows", [])
        for start, end in [tuple(datetime.fromisoformat(value) for value in raw)]
        if start.astimezone(IST).date() == today
    ]


def next_update(agent, now, *, scheduled=False):
    for start, end in session_windows(agent, now, scheduled=scheduled):
        if now < end:
            count = max(1, (now - start) // CADENCE + 1)
            boundary = start + count * CADENCE
            if boundary < end:
                return boundary
    return None


def health_code(agent, now):
    if not agent or agent.mode != "running":
        return "inactive"
    if not agent.heartbeat or now - agent.heartbeat >= GRACE:
        return "heartbeat_missing"
    if agent.runtime.get("state") == "data_unavailable":
        return "market_data_unavailable"
    if agent.runtime.get("session") == "open" and agent.runtime.get("stream") == "disconnected":
        return "stream_disconnected"
    return "healthy"


def transitions(db, state, owner, agent, now, *, scheduled=False):
    current = scheduled_health(agent, now) if scheduled else health_code(agent, now)
    if current in ("inactive", "healthy") and state.last_health in (None, "inactive", "healthy"):
        state.last_health = current
    if current == state.last_health:
        return
    if current == "inactive":
        state.last_health = current
        return
    if current != "healthy" and state.health_reported and now - state.health_reported < CADENCE:
        return
    messages = {
        "slot_missing": "System alert · Scheduled research cycle overdue.",
        "heartbeat_missing": "System alert · Research Agent heartbeat unavailable.",
        "market_data_unavailable": "System alert · Verified market data unavailable.",
        "stream_disconnected": "System alert · Market stream disconnected.",
        "healthy": "System recovery · Research Agent data checks have recovered.",
    }
    if (
        scheduled
        and current == "market_data_unavailable"
        and agent.runtime.get("error") in AUTH_ERRORS
    ):
        messages[current] = "Cloud system alert · Upstox authentication or access rejected."
    enqueue(db, owner, f"health:{now.isoformat()}", "health", messages[current], now)
    if current != "healthy":
        state.health_reported = now
    state.last_health = current


def snapshot_outcome(db, payload, due):
    """Exact endpoint from already recorded verified lower-timeframe observations."""
    for minutes in (15, 5):
        if (due - datetime.fromisoformat(payload["candle"])) % timedelta(minutes=minutes):
            continue
        candle = db.scalar(
            select(MarketObservation)
            .join(
                Instrument,
                Instrument.id == MarketObservation.instrument_id,
            )
            .where(
                Instrument.provider_key == INDEX_KEYS[payload["index"]],
                MarketObservation.kind == f"candle_{minutes}m",
                MarketObservation.source == "upstox",
                MarketObservation.quality == "completed",
                MarketObservation.observed_at == due - timedelta(minutes=minutes),
                MarketObservation.received_at >= due,
            )
            .order_by(MarketObservation.received_at.desc())
            .limit(1)
        )
        if candle:
            points = Decimal(candle.payload["close"]) - Decimal(payload["close"])
            return {
                "points": str(points),
                "direction": "up" if points > 0 else ("down" if points < 0 else "flat"),
            }
    return None


def verified_prices(db, starts):
    observation = MarketObservation
    rows = db.execute(
        select(Instrument.provider_key, observation.observed_at,
               observation.received_at, observation.payload)
        .join(Instrument, Instrument.id == observation.instrument_id)
        .where(
            Instrument.provider_key.in_(INDEX_KEYS.values()),
            observation.kind == "candle_15m", observation.source == "upstox",
            observation.quality == "completed", observation.observed_at.in_(starts.values()),
        )
        .order_by(observation.received_at.desc())
    )
    boundary = {start: due for due, start in starts.items()}
    prices = {}
    for instrument, start, received, payload in rows:
        if received >= boundary[start]:
            prices.setdefault((instrument, start), payload["close"])
    return prices


def project_scheduled_day(db, owner, windows, day, now):
    if not windows:
        return
    routine_expiry = max(end for _, end in windows) + timedelta(minutes=45)
    lifecycle_expiry = datetime.combine(day + timedelta(days=1), time.min, IST)
    existing = {
        normalize_event_key(row.event_key): row for row in scheduled_deliveries(db, owner, day)
    }
    slots = slot_rows(db, owner, day)
    starts = {end: start for start, end in candle_slots(windows, CADENCE).items()}
    prices = None
    for kind, due in schedule_events(windows):
        expires = routine_expiry if kind == "routine" else lifecycle_expiry
        if not due <= now < expires:
            continue
        identity = event_due(kind, due, day)
        entry = existing.get(identity)
        # Upgrade an unsent legacy row in place. Any previous send attempt keeps its lease/result.
        if entry is not None and (entry.status not in {"pending", "expired"} or entry.attempts):
            continue
        if kind == "routine":
            if entry is not None and entry.status == "pending" and entry.expires_at == expires:
                continue
            start = starts[due]
            readings = []
            for index, instrument in INDEX_KEYS.items():
                slot = slots.get(candle_key(start, index, "15m"))
                close = slot.payload.get("close") if slot is not None else None
                if close is None:
                    if prices is None:
                        prices = verified_prices(db, starts)
                    close = prices.get((instrument, start))
                if close is not None:
                    readings.append(f"{LABELS[index]} · {close}")
            if len(readings) != len(INDEX_KEYS):
                continue
            message = f"Market research update · {stamp(due)}\n" + "\n".join(readings)
            message += "\nVerified completed candles. Research only."
            delivery_kind = "market_update"
        elif kind == "report":
            report = db.scalar(records(owner, "report").where(AgentRecord.key == day.isoformat()))
            if report is None:
                continue
            message, delivery_kind = report_text(report), "report"
        elif kind == "open":
            message, delivery_kind = f"NSE market opened · {stamp(due)}", "market_open"
        else:
            message, delivery_kind = f"NSE session closed · {stamp(due)}", "market_close"
        if entry is not None:
            if entry.status == "expired" or entry.expires_at != expires or kind == "report":
                entry.message = message
                entry.expires_at = expires
                entry.status = "pending"
                entry.error = None
                entry.updated_at = now
        else:
            enqueue(db, owner, ":".join(identity), delivery_kind, message, now, expires=expires)


def late_notice(db, row, now):
    kind, value = normalize_event_key(row.event_key)
    if kind not in {"open", "routine", "close", "report"}:
        return row.message
    try:
        if kind == "report":
            calendar = db.get(ResearchSession, date.fromisoformat(value))
            if not calendar or not calendar.windows:
                return row.message
            due = max(datetime.fromisoformat(end) for _, end in calendar.windows) + REPORT_DELAY
        else:
            due = datetime.fromisoformat(value)
        if now - due > NOTICE_GRACE:
            return f"Delayed research notice · scheduled {stamp(due)}\n{row.message}"
    except ValueError:
        pass
    return row.message


def project(db, state, now, *, scheduled=False):
    owner = db.scalar(select(User.id))
    if owner is None:
        return
    agent = db.get(AgentState, owner)
    transitions(db, state, owner, agent, now, scheduled=scheduled)
    windows = session_windows(agent, now, scheduled=scheduled)
    day = now.astimezone(IST).date()
    since = max(datetime.combine(day, time.min, IST), state.started_at)
    known = set(
        db.scalars(
            select(TelegramDelivery.event_key).where(
                TelegramDelivery.user_id == owner,
                TelegramDelivery.created_at >= since,
            )
        )
    )

    def emit(key, kind, message, *, expires=None):
        if key not in known:
            enqueue(db, owner, key, kind, message, now, expires=expires)
            known.add(key)

    if scheduled and windows:
        premarket = agent.runtime.get("premarket", {})
        if premarket.get("day") == day.isoformat():
            auth = premarket.get("upstox", "unavailable")
            detail = "OK for both indices" if auth == "ok" else auth.replace("_", " ")
            expiry = premarket.get("expires_on")
            expiry_text = f"\nConfigured token expiry · {expiry}" if expiry else ""
            emit(
                f"pre-market:{day}",
                "health",
                f"Cloud pre-market health · {day}\nDatabase and scheduler reachable."
                f"\nUpstox market data · {detail}{expiry_text}",
            )
            if expiry and date.fromisoformat(expiry) <= day + timedelta(days=14):
                emit(
                    f"upstox-expiry:{day}:{expiry}",
                    "health",
                    f"Cloud system alert · Review Upstox token expiry ({expiry}).",
                )

    if scheduled:
        project_scheduled_day(db, owner, windows, day, now)
    for start, end in (() if scheduled else windows):
        start_is_current = start >= state.started_at
        if start_is_current and start <= now < end:
            emit(
                f"open:{start.isoformat()}",
                "market_open",
                f"NSE market opened · {stamp(start)}",
                expires=end,
            )
        if end >= state.started_at and end <= now:
            emit(f"close:{end.isoformat()}", "market_close", f"NSE session closed · {stamp(end)}")
        due = start + ((now - start) // CADENCE) * CADENCE
        if start < due and due + timedelta(seconds=15) <= now < end and due >= state.started_at:
            emit(
                f"routine:{due.isoformat()}",
                "market_update",
                f"Market update · {stamp(due)}\n{market_text(agent, now)}",
                expires=min(end, due + CADENCE),
            )
    rows = db.scalars(
        records(owner, "notification")
        .where(AgentRecord.created_at >= since, AgentRecord.key.startswith("regime:"))
        .order_by(AgentRecord.created_at.desc())
        .limit(200)
    )
    for row in rows:
        parts = row.payload["message"].split()
        if len(parts) != 3 or parts[0] not in LABELS or parts[1] != "regime":
            continue
        if parts[2] not in {"bullish", "bearish", "neutral", "insufficient_history"}:
            continue
        # At most one alert per index and 5-minute interval.
        bucket = int(row.created_at.timestamp()) // 300
        message = f"{LABELS[parts[0]]} regime · {parts[2].replace('_', ' ')}"
        emit(f"regime:{parts[0]}:{bucket}", "regime", message)

    signals = db.scalars(
        records(owner, "signal")
        .where(AgentRecord.created_at >= since)
        .order_by(AgentRecord.created_at.desc())
        .limit(1000)
    )
    for row in signals:
        payload = row.payload
        start = datetime.fromisoformat(payload["candle"])
        step = timedelta(minutes=MINUTES[payload["interval"]])
        completed = payload.get("completed_at")
        completion = datetime.fromisoformat(completed) if completed else start + step
        expires = completion + FRESHNESS if scheduled else None
        if expires is None or now < expires:
            emit(f"signal:{row.key}", "signal", signal_text(payload), expires=expires)
        for minutes in (15, 45):
            due = completion + timedelta(minutes=minutes)
            key = f"outcome:{minutes}:{row.key}"
            if now < due or key in known:
                continue
            session_end = payload.get("session_end")
            same_window = (
                due <= datetime.fromisoformat(session_end)
                if session_end
                else any(opened <= start and due <= closed for opened, closed in windows)
            )
            result = payload.get("minute_outcomes", {}).get(str(minutes))
            if not result and same_window and now < due + GRACE:
                continue
            if not result and same_window and payload["interval"] == "1h":
                result = snapshot_outcome(db, payload, due)
            label = LABELS[payload["index"]]
            detail = (
                f"{result['direction']} · {result['points']} index points"
                if result
                else "Verified outcome unavailable"
            )
            emit(
                key,
                "outcome",
                f"{label} · {payload['strategy']} · {minutes}m result · {stamp(due)}\n"
                f"{detail}\nIndex movement only.",
            )

    if not scheduled and windows and now >= max(end for _, end in windows):
        report = db.scalar(
            records(owner, "report").where(
                AgentRecord.key == day.isoformat(), AgentRecord.created_at >= since
            )
        )
        if report is not None:
            emit(f"report:{day}", "report", report_text(report))


def claim(db, state, now, *, cloud=False, event_key=None):
    scope = () if event_key is None else (TelegramDelivery.event_key == event_key,)
    # In-flight rows retain a lease across process crashes. At attempt exhaustion,
    # a crash is resolved terminally once that lease expires.
    if cloud:
        db.execute(
            update(TelegramDelivery)
            .where(
                *scope, TelegramDelivery.status == "pending", TelegramDelivery.kind == "signal",
                TelegramDelivery.expires_at.is_(None),
                TelegramDelivery.available_at <= now,
            )
            .values(status="expired", updated_at=now, error="legacy_signal_expired")
        )
        db.execute(
            update(TelegramDelivery)
            .where(
                *scope,
                TelegramDelivery.status == "pending",
                TelegramDelivery.attempts > 0,
                TelegramDelivery.error.is_(None),
                TelegramDelivery.available_at <= now,
            )
            .values(status="failed", updated_at=now, error="delivery_unconfirmed")
        )
    db.execute(
        update(TelegramDelivery)
        .where(
            *scope,
            TelegramDelivery.status == "pending",
            TelegramDelivery.expires_at <= now,
            TelegramDelivery.available_at <= now,
        )
        .values(status="expired", updated_at=now, error="event_expired")
    )
    db.execute(
        update(TelegramDelivery)
        .where(
            *scope,
            TelegramDelivery.status == "pending",
            TelegramDelivery.attempts >= MAX_ATTEMPTS,
            TelegramDelivery.available_at <= now,
        )
        .values(status="failed", updated_at=now, error="attempts_exhausted")
    )

    if state.send_after and state.send_after > now:
        return None
    events = (
        select(TelegramDelivery)
        .where(
            *scope,
            TelegramDelivery.status == "pending",
            TelegramDelivery.available_at <= now,
        )
        .order_by(
            *(
                (
                    case(
                        (TelegramDelivery.kind.in_(["market_open", "market_close", "report"]), 0),
                        (TelegramDelivery.kind == "signal", 1),
                        (TelegramDelivery.kind == "market_update", 2),
                        (TelegramDelivery.kind.startswith("stock_"), 4),
                        else_=3,
                    ),
                    case(
                        (TelegramDelivery.kind == "market_update", TelegramDelivery.event_key),
                    ).desc().nulls_last(),
                )
                if cloud else (
                    case(
                        (TelegramDelivery.kind.startswith("stock_"), 2),
                        (TelegramDelivery.kind == "market_update", 1),
                        else_=0,
                    ),
                )
            ),
            TelegramDelivery.available_at, TelegramDelivery.id,
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    row = db.scalar(events)
    if row is None:
        return None
    row.attempts += 1
    if cloud:
        row.error = None
    row.available_at = now + LEASE
    row.updated_at = now
    state.send_after = now + timedelta(seconds=1)
    return row.id, late_notice(db, row, now) if cloud else row.message


def finish(db, state, identifier, now, error=None):
    row = db.get(TelegramDelivery, identifier)
    row.updated_at = now
    if error is None:
        row.status = "sent"
        row.delivered_at = now
        row.error = None
        return
    row.error = error.code
    if error.retry_after:
        state.send_after = max(state.send_after or now, now + timedelta(seconds=error.retry_after))
    if error.permanent or row.attempts >= MAX_ATTEMPTS:
        row.status = "failed"
        return
    delay = max(error.retry_after, min(300, 5 * 2 ** (row.attempts - 1)))
    row.available_at = now + timedelta(seconds=delay)


def delivery_counts(db, owner):
    return dict(
        db.execute(
            select(TelegramDelivery.status, func.count())
            .where(TelegramDelivery.user_id == owner)
            .group_by(TelegramDelivery.status)
        ).all()
    )
