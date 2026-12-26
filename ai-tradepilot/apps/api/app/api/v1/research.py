import csv
from io import StringIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.api.dependencies import Authenticated, Database, require_csrf
from app.core.exceptions import ApiError
from app.models import (
    ResearchEquity,
    ResearchJob,
    ResearchResult,
    ResearchStrategyConfig,
    ResearchTrade,
    Strategy,
)
from app.research.contracts import Backtest, JobView, Parameters, Window
from app.research.history import coverage as inspect_coverage
from app.research.history import dates
from app.research.jobs import enqueue
from app.research.strategies import STRATEGIES

router = APIRouter(prefix="/research", tags=["Historical research"])
write = [Depends(require_csrf)]


def strategy_row(db, slug):
    row = db.scalar(
        select(Strategy).where(Strategy.slug == f"research-{slug}", Strategy.version == 1)
    )
    if row is None or slug not in STRATEGIES:
        raise ApiError(404, "strategy_missing", "Unknown research strategy.")
    return row


def get_parameters(db, user_id, strategy_id):
    value = db.scalar(
        select(ResearchStrategyConfig.parameters).where(
            ResearchStrategyConfig.user_id == user_id,
            ResearchStrategyConfig.strategy_id == strategy_id,
        )
    )
    return Parameters.model_validate(value) if value else Parameters()


def user_job(db, user_id, job_id, lock=False):
    query = select(ResearchJob).where(
        ResearchJob.user_id == user_id,
        ResearchJob.id == job_id,
        ResearchJob.kind.in_(("sync", "backtest")),
    )
    job = db.scalar(query.with_for_update() if lock else query)
    if not job:
        raise ApiError(404, "research_job_missing", "Research job was not found.")
    return job


def outcome(db, user_id, job_id):
    job = user_job(db, user_id, job_id)
    result = db.get(ResearchResult, job.id)
    if result is None:
        raise ApiError(409, "result_unavailable", "This job has no completed backtest results.")
    return result.payload


@router.get("/coverage")
def coverage(window: Annotated[Window, Query()], db: Database, active: Authenticated):
    rows = inspect_coverage(db, window)
    fields = ("expected", "stored", "missing", "duplicates", "invalid", "conflicts", "status")
    return {
        "window": window,
        "source": "upstox",
        "mode": "index",
        "complete_days": sum(row.status == "complete" for row in rows.values()),
        "stored_bars": sum(row.stored for row in rows.values()),
        "options_available": False,
        "days": [
            {
                "day": day,
                **(
                    {field: getattr(rows[day], field) for field in fields}
                    if day in rows
                    else {"status": "unsynced"}
                ),
            }
            for day in dates(window.start, window.end)
        ],
    }


@router.post("/sync", dependencies=write, status_code=202)
def sync(window: Window, request: Request, db: Database, active: Authenticated) -> JobView:
    if request.app.state.market.provider.source != "upstox":
        raise ApiError(409, "real_history_unavailable", "Configure Upstox read-only market data.")
    return JobView.model_validate(
        enqueue(db, active.user.id, "sync", window.model_dump(mode="json"))
    )


@router.get("/strategies")
def strategies(db: Database, active: Authenticated):
    return [
        {
            "slug": slug,
            "name": details[0],
            "entry": details[1],
            "exit": details[2],
            "requires": details[3],
            "parameters": get_parameters(db, active.user.id, strategy_row(db, slug).id),
            "version": 1,
            "index_supported": slug != "vwap",
        }
        for slug, details in STRATEGIES.items()
    ]


@router.put("/strategies/{slug}", dependencies=write)
def configure(slug: str, parameters: Parameters, db: Database, active: Authenticated) -> Parameters:
    row = strategy_row(db, slug)
    value = parameters.model_dump(mode="json")
    stmt = insert(ResearchStrategyConfig).values(
        user_id=active.user.id,
        strategy_id=row.id,
        parameters=value,
    )
    db.execute(
        stmt.on_conflict_do_update(
            constraint="uq_research_user_strategy", set_={"parameters": value}
        )
    )
    db.commit()
    return parameters


@router.post("/backtests", dependencies=write, status_code=202)
def backtest(body: Backtest, db: Database, active: Authenticated) -> JobView:
    if body.mode == "options":
        raise ApiError(
            409,
            "option_history_unavailable",
            "Options P&L requires actual historical premiums, expiry and lot sizes.",
        )
    if body.strategy == "vwap":
        raise ApiError(
            409, "volume_unavailable", "Index candles lack actual traded volume for VWAP."
        )
    row = strategy_row(db, body.strategy)
    config = body.model_copy(
        update={"parameters": body.parameters or get_parameters(db, active.user.id, row.id)}
    )
    return JobView.model_validate(
        enqueue(db, active.user.id, "backtest", config.model_dump(mode="json"), row.id)
    )


@router.get("/jobs")
def jobs(db: Database, active: Authenticated) -> list[JobView]:
    return [
        JobView.model_validate(job)
        for job in db.scalars(
            select(ResearchJob)
            .where(
                ResearchJob.user_id == active.user.id, ResearchJob.kind.in_(("sync", "backtest"))
            )
            .order_by(ResearchJob.created_at.desc(), ResearchJob.id)
            .limit(30)
        )
    ]


@router.get("/jobs/{job_id}")
def status(job_id: UUID, db: Database, active: Authenticated) -> JobView:
    return JobView.model_validate(user_job(db, active.user.id, job_id))


@router.post("/jobs/{job_id}/cancel", dependencies=write)
def cancel(job_id: UUID, db: Database, active: Authenticated) -> JobView:
    job = user_job(db, active.user.id, job_id, lock=True)
    if job.status in ("queued", "running"):
        job.cancel_requested = True
        if job.status == "queued":
            job.status = "cancelled"
    result = JobView.model_validate(job)
    db.commit()
    return result


@router.get("/backtests/{job_id}/results")
def results(job_id: UUID, db: Database, active: Authenticated):
    return outcome(db, active.user.id, job_id)


def trade_rows(db, job_id):
    return db.scalars(
        select(ResearchTrade).where(ResearchTrade.job_id == job_id).order_by(ResearchTrade.sequence)
    ).all()


@router.get("/backtests/{job_id}/trades")
def trades(job_id: UUID, db: Database, active: Authenticated):
    outcome(db, active.user.id, job_id)
    return [{"sequence": row.sequence, **row.payload} for row in trade_rows(db, job_id)]


@router.get("/backtests/{job_id}/equity")
def equity(job_id: UUID, db: Database, active: Authenticated):
    outcome(db, active.user.id, job_id)
    return [
        {"day": row.day, "equity": str(row.equity), "drawdown": str(row.drawdown)}
        for row in db.scalars(
            select(ResearchEquity)
            .where(ResearchEquity.job_id == job_id)
            .order_by(ResearchEquity.day)
        )
    ]


@router.get("/backtests/{job_id}/comparison")
def comparison(job_id: UUID, db: Database, active: Authenticated):
    return outcome(db, active.user.id, job_id)["comparison"]


@router.get("/backtests/{job_id}/export.csv")
def export_csv(job_id: UUID, db: Database, active: Authenticated):
    outcome(db, active.user.id, job_id)
    stream = StringIO()
    fields = [
        "sequence",
        "day",
        "entry_at",
        "exit_bar_at",
        "entry_price",
        "exit_price",
        "units",
        "gross",
        "charges",
        "net",
        "reason",
        "regime",
    ]
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in trade_rows(db, job_id):
        writer.writerow({"sequence": row.sequence, **row.payload})
    return Response(
        stream.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="research-{job_id}.csv"'},
    )
