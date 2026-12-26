from datetime import date as Date
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import literal, select

from app.agent.service import records
from app.api.dependencies import Authenticated, Database
from app.brokers.base import IST
from app.equity.service import state
from app.intelligence.evaluate import build_report
from app.intelligence.evidence import DECISION, QUOTE, REPORT, REVISION, SIGNAL, key_for
from app.intelligence.validation import chronological
from app.models import AgentRecord

router = APIRouter(prefix="/strategy-intelligence", tags=["Strategy Intelligence"])


@router.get("")
def overview(
    db: Database, active: Authenticated,
    day: Annotated[Date | None, Query()] = None,
    from_day: Annotated[Date | None, Query()] = None,
):
    owner = active.user.id
    today = datetime.now(IST).date()
    portfolio = state(db, owner)
    query = select(AgentRecord.payload.op("-")(literal("signal_outcomes"))).where(
        AgentRecord.user_id == owner, AgentRecord.kind == REPORT,
        AgentRecord.key <= (day or today).isoformat(),
    )
    if from_day:
        query = query.where(AgentRecord.key >= from_day.isoformat())
    past = list(db.scalars(query.order_by(AgentRecord.key.desc()).limit(120)))
    saved = past[0] if past and (not day or past[0]["day"] == day.isoformat()) else None
    selected = day or (today if portfolio["day"] == today.isoformat() else None)
    if selected and (saved is None or saved["day"] != selected.isoformat()):
        same_day = portfolio["day"] == selected.isoformat()
        saved = build_report(db, owner, selected, {
            "realized_pnl": portfolio["daily_pnl"] if same_day else None,
            "entries": portfolio["entries"] if same_day else None,
            "exit_unresolved": bool(portfolio.get("unresolved")) if same_day else None,
        })
        saved["finalized"] = False
    elif saved:
        saved = dict(saved, finalized=True)
    return {
        "report": {key: value for key, value in saved.items() if key != "signal_outcomes"}
        if saved else None,
        "available_days": [report["day"] for report in past],
        "validation": chronological(past),
    }


@router.get("/outcomes")
def outcomes(
    db: Database, active: Authenticated, day: Date,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    report = db.scalar(records(active.user.id, REPORT).where(AgentRecord.key == day.isoformat()))
    if not report:
        return {"day": day, "total": 0, "outcomes": {}}
    rows = sorted(report.payload["signal_outcomes"].items())
    return {"day": day, "total": len(rows), "outcomes": dict(rows[offset:offset + 100])}


@router.get("/evidence")
def candidate_evidence(
    db: Database, active: Authenticated,
    instrument: Annotated[str, Query(pattern=r"^NSE_EQ\|INE[A-Z0-9]{9}$")],
    cutoff: datetime,
):
    if cutoff.utcoffset() is None:
        return {"signal": None, "observations": [], "decisions": [], "revisions": []}
    owner = active.user.id
    key = key_for(instrument, cutoff)
    signal = db.scalar(records(owner, SIGNAL).where(AgentRecord.key == key))

    def items(kind, prefix):
        query = records(owner, kind).where(AgentRecord.key.startswith(prefix + ":"))
        return [row.payload for row in db.scalars(query.order_by(AgentRecord.key))]

    return {
        "signal": signal.payload if signal else None,
        "observations": items(QUOTE, key),
        "decisions": items(DECISION, key),
        "revisions": items(REVISION, key_for(instrument, cutoff - timedelta(minutes=15))),
    }
