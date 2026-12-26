from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select, update

from app.agent.service import (
    Configuration,
    permission,
    record,
    records,
    scheduled_health,
    state_for_update,
    status_view,
    summarize,
    verify_state,
)
from app.api.dependencies import Authenticated, Database, require_csrf
from app.brokers.base import INDEX_KEYS
from app.cloud.coverage import daily_coverage
from app.core.exceptions import ApiError
from app.models import AgentRecord, AgentState, ResearchJob, TelegramDelivery, TelegramState
from app.research.jobs import AUTOMATED_SYNC
from app.services.health import readiness
from app.telegram.outbox import delivery_counts, enqueue, next_update

router = APIRouter(prefix="/agent", tags=["Research agent"])
write = [Depends(require_csrf)]
Feed = Literal["job", "activity", "signal", "notification", "report"]


@router.get("/status")
def status(request: Request, db: Database, active: Authenticated):
    now = datetime.now(UTC)
    cloud = request.app.state.settings.cloud
    owner = active.user.id
    result = status_view(db.get(AgentState, owner), now, cloud=cloud)
    if cloud:
        result["cloud_coverage"] = daily_coverage(db, owner, now)
    return result


@router.put("/configuration", dependencies=write)
def configure(body: Configuration, request: Request, db: Database, active: Authenticated):
    if request.app.state.settings.cloud and (
        body.interval != "15m" or set(body.indexes) != set(INDEX_KEYS) or body.sync_history
    ):
        raise ApiError(422, "cloud_configuration", "Scheduled research uses both indices at 15m.")
    user = active.user.id
    state = state_for_update(db, user)
    verify_state(state)
    state.config = body.model_dump()
    record(
        db,
        user,
        "activity",
        datetime.now(UTC).isoformat(),
        {"action": "configure", "config": state.config},
    )
    db.commit()
    return state.config


@router.post("/control/{action}", dependencies=write)
def control(
    action: Literal["start", "pause", "stop"], request: Request, db: Database, active: Authenticated
):
    user = active.user.id
    state = state_for_update(db, user)
    now = datetime.now(UTC)
    mode = {"start": "running", "pause": "paused", "stop": "disabled"}[action]
    if state.mode != mode:
        state.mode = mode
        state.heartbeat = None
        state.runtime = (
            {}
            if mode == "running"
            else {
                key: value
                for key, value in state.runtime.items()
                if key in ("last_cycle", "last_candle", "rejection")
            }
        )
        if mode != "running":
            db.execute(
                update(ResearchJob)
                .where(
                    ResearchJob.user_id == user,
                    ResearchJob.kind == AUTOMATED_SYNC,
                    ResearchJob.status.in_(["queued", "running"]),
                )
                .values(cancel_requested=True)
            )
        record(db, user, "activity", now.isoformat(), {"action": action})
    db.commit()
    return status_view(state, now, cloud=request.app.state.settings.cloud)


@router.get("/history/{kind}")
def history(
    kind: Feed,
    db: Database,
    active: Authenticated,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
):
    items = list(
        db.scalars(
            records(active.user.id, kind)
            .order_by(AgentRecord.created_at.desc(), AgentRecord.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    linked_ids = [
        UUID(row.payload["research_job_id"])
        for row in items
        if kind == "job" and "research_job_id" in row.payload
    ]
    linked = (
        {
            str(job.id): job
            for job in db.scalars(
                select(ResearchJob).where(
                    ResearchJob.id.in_(linked_ids),
                    ResearchJob.user_id == active.user.id,
                    ResearchJob.kind == AUTOMATED_SYNC,
                )
            )
        }
        if linked_ids
        else {}
    )
    result = []
    for row in items:
        payload = row.payload
        job = linked.get(payload.get("research_job_id")) if kind == "job" else None
        if job:
            payload = {
                **payload,
                "state": job.status,
                "progress": job.progress,
                "error": job.error,
                "cancel_requested": job.cancel_requested,
            }
        result.append(
            {
                "id": row.id,
                "key": row.key,
                "created_at": row.created_at,
                "read": row.read,
                "payload": payload,
            }
        )
    return result


@router.post("/notifications/{item_id}/read", dependencies=write)
def mark_read(item_id: UUID, db: Database, active: Authenticated):
    item = db.scalar(records(active.user.id, "notification").where(AgentRecord.id == item_id))
    if item is None:
        raise ApiError(404, "notification_missing", "Notification does not exist.")
    item.read = True
    db.commit()
    return {"read": True}


@router.get("/notifications/unread")
def unread(db: Database, active: Authenticated):
    return {
        "count": db.scalar(
            select(func.count()).select_from(
                records(active.user.id, "notification")
                .where(AgentRecord.read.is_(False))
                .subquery()
            )
        )
    }


@router.get("/shadow")
def shadow(db: Database, active: Authenticated):
    user = active.user.id

    def query(kind):
        return (
            records(user, kind)
            .order_by(AgentRecord.created_at.desc(), AgentRecord.id.desc())
            .limit(1000)
        )

    stats = summarize(list(db.scalars(query("cycle"))))
    stats["scope"] = "latest 1000 cycles and latest 1000 candidates"
    stats["outcomes"] = dict(
        Counter(
            f"{horizon}:{value['direction']}"
            for row in db.scalars(query("signal"))
            for horizon, value in row.payload["outcomes"].items()
        )
    )
    return stats


@router.get("/permission")
def execution(request: Request, db: Database, active: Authenticated):
    now = datetime.now(UTC)
    market_session = request.app.state.market.session(now, "NFO")
    return permission(db, active.user.id, request.app.state.paper, market_session)


@router.get("/health")
def health(request: Request, db: Database, active: Authenticated):
    state = request.app.state
    usage = getrusage(RUSAGE_SELF)
    try:
        memory_bytes = int(Path("/sys/fs/cgroup/memory.current").read_text())
    except (OSError, ValueError):
        memory_bytes = None
    client = getattr(state.market.provider, "client", None)
    slot_status = {}
    if state.settings.cloud:
        slot_status["scheduled"] = scheduled_health(
            db.get(AgentState, active.user.id), datetime.now(UTC)
        )
    return {
        **slot_status,
        **readiness(state.engine, state.cache, cloud=state.settings.cloud),
        "stream": state.market.stream_status,
        "api_cpu_seconds_since_start": round(usage.ru_utime + usage.ru_stime, 3),
        "api_peak_rss_kib": usage.ru_maxrss,
        "api_container_memory_bytes": memory_bytes,
        **(client.usage() if client is not None else {}),
    }


@router.post("/jobs/{item_id}/cancel", dependencies=write)
def cancel_job(item_id: UUID, db: Database, active: Authenticated):
    state_for_update(db, active.user.id)
    item = db.scalar(records(active.user.id, "job").where(AgentRecord.id == item_id))
    if item is None:
        raise ApiError(404, "job_missing", "Scheduled job does not exist.")
    if item.payload.get("research_job_id"):
        job = db.scalar(
            select(ResearchJob)
            .where(
                ResearchJob.id == UUID(item.payload["research_job_id"]),
                ResearchJob.user_id == active.user.id,
                ResearchJob.kind == AUTOMATED_SYNC,
            )
            .with_for_update()
        )
        if job is None or job.cancel_requested or job.status not in ("queued", "running"):
            raise ApiError(409, "job_finished", "The related sync is finished or cancelling.")
        job.cancel_requested = True
    elif item.payload["state"] == "pending":
        item.payload = {**item.payload, "state": "cancelled"}
    else:
        raise ApiError(409, "job_finished", "The scheduled job has already finished.")
    record(
        db,
        active.user.id,
        "activity",
        f"cancel:{item_id}",
        {
            "action": "cancel",
            "job": str(item_id),
        },
    )
    db.commit()
    return item.payload


@router.get("/telegram")
def telegram_status(request: Request, db: Database, active: Authenticated):
    now = datetime.now(UTC)
    enabled = request.app.state.settings.telegram_enabled
    state = db.get(TelegramState, 1)
    owner = active.user.id
    counts = delivery_counts(db, owner)
    items = list(db.scalars(select(TelegramDelivery).where(
        TelegramDelivery.user_id == owner,
    ).order_by(TelegramDelivery.created_at.desc(), TelegramDelivery.id.desc()).limit(12)))
    last = db.scalar(select(func.max(TelegramDelivery.delivered_at)).where(
        TelegramDelivery.user_id == owner,
    ))
    health = "disabled"
    cloud = request.app.state.settings.cloud
    if enabled and cloud:
        health = "connected" if state and state.heartbeat and (
            now - state.heartbeat < timedelta(minutes=18)
        ) else "waiting_for_worker"
    elif enabled:
        health = "waiting_for_worker"
        if state and state.heartbeat and now - state.heartbeat < timedelta(seconds=90):
            health = state.poll_error or "connecting"
            if state.poll_error is None and state.poll_ok:
                health = "connected" if now - state.poll_ok < timedelta(seconds=90) else "degraded"
    return {
        "enabled": enabled, "health": health,
        "last_delivery": last, "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0) + counts.get("expired", 0),
        "next_update": (
            next_update(db.get(AgentState, owner), now, scheduled=cloud) if enabled else None
        ),
        "history": [{
            "id": row.id, "kind": row.kind, "status": row.status, "attempts": row.attempts,
            "created_at": row.created_at, "delivered_at": row.delivered_at, "error": row.error,
        } for row in items],
    }


@router.post("/telegram/test", status_code=202, dependencies=write)
def telegram_test(request: Request, db: Database, active: Authenticated):
    if not request.app.state.settings.telegram_enabled:
        raise ApiError(409, "telegram_disabled", "Telegram notifications are disabled.")
    owner = active.user.id
    now = datetime.now(UTC)
    bucket = int(now.timestamp()) // 60
    identifier = enqueue(
        db, owner, f"test:{bucket}", "test",
        "AI TradePilot · Test notification. Your private Telegram delivery is working.",
        now, expires=now + timedelta(minutes=10),
    )
    if identifier is None:
        raise ApiError(429, "telegram_test_rate_limited", "A test was already queued this minute.")
    db.commit()
    return {"queued": True}
