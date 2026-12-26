from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.agent.service import records
from app.api.dependencies import Authenticated, Database, require_csrf
from app.models import AgentRecord, AgentState
from app.scanner.service import configuration, last_scan, load, put
from app.scanner.universe import ScannerConfiguration

router = APIRouter(prefix="/scanner", tags=["Stock scanner"])


@router.get("")
def status(db: Database, active: Authenticated):
    owner = active.user.id
    config = configuration(db, owner)
    scan = last_scan(db, owner)
    state = load(db, owner, "stock-status", "latest")
    report = db.scalar(records(owner, "stock-report").order_by(AgentRecord.key.desc()).limit(1))
    last_success = db.scalar(
        records(owner, "stock-scan").where(
            AgentRecord.payload["scanned"].as_integer() > 0,
        ).order_by(AgentRecord.key.desc()).limit(1)
    )
    payload = scan.payload if scan else None
    agent = db.get(AgentState, owner)
    now = datetime.now(UTC)
    session_open = agent is not None and any(
        datetime.fromisoformat(start) + timedelta(minutes=15) <= now < datetime.fromisoformat(end)
        for start, end in agent.runtime.get("nse_windows", [])
    )
    return {
        "configuration": config.model_dump(),
        "latest": {key: value for key, value in payload.items() if key != "active_signals"}
        if payload else None,
        "worker": state.payload if state else None,
        "last_success": last_success.payload["cutoff"] if last_success else None,
        "watchlist": report.payload["watchlist"] if report else [],
        "heartbeat_overdue": bool(state and session_open and (
            now - datetime.fromisoformat(state.payload["heartbeat"])
            > timedelta(minutes=25)
        )),
    }


@router.put("/configuration", dependencies=[Depends(require_csrf)])
def configure(body: ScannerConfiguration, db: Database, active: Authenticated):
    put(db, active.user.id, "stock-config", "settings", body.model_dump())
    db.commit()
    return body


@router.get("/signals")
def signals(
    db: Database, active: Authenticated,
    instrument: Annotated[str | None, Query(max_length=96)] = None,
):
    query = records(active.user.id, "stock-signal")
    if instrument:
        query = query.where(AgentRecord.payload["instrument_key"].as_string() == instrument)
    query = query.order_by(AgentRecord.created_at.desc()).limit(50)
    return [row.payload for row in db.scalars(query)]
