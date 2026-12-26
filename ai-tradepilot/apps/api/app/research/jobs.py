import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from threading import Event, Thread
from time import monotonic

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.brokers.base import ProviderError
from app.core.exceptions import ApiError
from app.models import ResearchEquity, ResearchJob, ResearchResult, ResearchTrade
from app.research.contracts import Backtest, Window
from app.research.evaluate import evaluate
from app.research.history import download

WORKER_LOCK = 503197
QUEUE_LOCK = 503198
AUTOMATED_SYNC = "agent-sync"
MAX_ACTIVE = 4
log = logging.getLogger(__name__)


def enqueue(db, user_id, kind, config, strategy_id=None, *, commit=True):
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": QUEUE_LOCK})
    active = db.scalars(
        select(ResearchJob).where(ResearchJob.status.in_(["queued", "running"])).limit(MAX_ACTIVE)
    ).all()
    for job in active:
        if (
            job.user_id == user_id
            and job.kind == kind
            and job.config == config
            and not job.cancel_requested
        ):
            return job
    if len(active) >= MAX_ACTIVE:
        raise ApiError(429, "research_queue_full", "The local research queue is full.")
    job = ResearchJob(
        user_id=user_id,
        kind=kind,
        config=config,
        strategy_id=strategy_id,
        status="queued",
        progress=0,
        cancel_requested=False,
    )
    db.add(job)
    if commit:
        db.commit()
    else:
        db.flush()
    return job


class Interrupted(Exception):
    pass


class SessionOpened(Exception):
    pass


class ResearchWorker:
    def __init__(self, engine, provider):
        self.engine = engine
        self.provider = provider
        self.stop = Event()
        self.thread = Thread(target=self.run, name="tradepilot-research", daemon=True)

    def run(self):
        while not self.stop.is_set():
            try:
                if not self.run_once():
                    self.stop.wait(1)
            except Exception:
                log.exception("Research worker iteration failed")
                self.stop.wait(2)

    def run_once(self):
        # Session-level lock survives commits. A crash releases it and the next worker
        # can reset the orphaned job. History checkpoints already committed remain valid.
        with self.engine.connect() as connection:
            locked = connection.scalar(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": WORKER_LOCK}
            )
            connection.commit()
            if not locked:
                return False
            try:
                with Session(self.engine, expire_on_commit=False) as db:
                    db.execute(
                        update(ResearchJob)
                        .where(
                            ResearchJob.status.in_(["queued", "running"]),
                            ResearchJob.cancel_requested,
                        )
                        .values(status="cancelled")
                    )
                    db.execute(
                        update(ResearchJob)
                        .where(ResearchJob.status == "running")
                        .values(status="queued", progress=0)
                    )
                    job = db.scalar(
                        select(ResearchJob)
                        .where(ResearchJob.status == "queued", ResearchJob.kind != AUTOMATED_SYNC)
                        .order_by(ResearchJob.created_at, ResearchJob.id)
                        .limit(1)
                        .with_for_update()
                    )
                    if job is None and getattr(self.provider, "source", None) == "upstox":
                        job = db.scalar(
                            select(ResearchJob)
                            .where(
                                ResearchJob.status == "queued", ResearchJob.kind == AUTOMATED_SYNC
                            )
                            .order_by(ResearchJob.created_at, ResearchJob.id)
                            .limit(1)
                            .with_for_update(skip_locked=True)
                        )
                        if job is not None:
                            try:
                                if self.provider.session(datetime.now(UTC), "NSE"):
                                    job = None
                            except ProviderError:
                                job = None
                    if job:
                        job.status = "running"
                    db.commit()
                if job is None:
                    return False
                self.execute(job)
                return True
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": WORKER_LOCK})
                connection.commit()

    def execute(self, job):
        last_check = 0.0

        def checkpoint(progress=None):
            nonlocal last_check
            if self.stop.is_set():
                raise Interrupted
            now = monotonic()
            if progress is None and now - last_check < 0.25:
                return
            last_check = now
            if job.kind == AUTOMATED_SYNC:
                try:
                    if self.provider.session(datetime.now(UTC), "NSE"):
                        raise SessionOpened
                except ProviderError:
                    raise SessionOpened from None
            with Session(self.engine) as db:
                if db.scalar(select(ResearchJob.cancel_requested).where(ResearchJob.id == job.id)):
                    raise Interrupted
                if progress is not None:
                    db.execute(
                        update(ResearchJob)
                        .where(ResearchJob.id == job.id)
                        .values(progress=progress)
                    )
                    db.commit()

        status, error, output = "completed", None, None
        try:
            if job.kind in ("sync", AUTOMATED_SYNC):
                download(self.engine, self.provider, Window.model_validate(job.config), checkpoint)
            elif job.kind.startswith("ml-"):
                from app.ml.jobs import execute

                output = execute(self.engine, self.provider, job, checkpoint)
            else:
                config = Backtest.model_validate(job.config)
                output = evaluate(self.engine, config, checkpoint)
        except SessionOpened:
            status = "queued"
        except Interrupted:
            status = "queued" if self.stop.is_set() else "cancelled"
        except (ApiError, ProviderError) as exc:
            status = "failed"
            error = f"{exc.code}: {exc}" if isinstance(exc, ApiError) else exc.code
        except Exception:
            log.exception("Research job failed")
            status, error = "failed", "research_failed"
        with Session(self.engine) as db, db.begin():
            active = db.scalar(
                select(ResearchJob).where(ResearchJob.id == job.id).with_for_update()
            )
            if active.cancel_requested:
                status = "cancelled"
            if status == "completed" and output and active.kind.startswith("ml-"):
                from app.ml.jobs import persist

                persist(db, active, output)
            elif status == "completed" and output:
                trades, equity = output.pop("trades"), output.pop("equity")

                def encode(value):
                    return jsonable_encoder(value, custom_encoder={Decimal: str})

                db.add(ResearchResult(job_id=active.id, payload=encode(output)))
                db.add_all(
                    ResearchTrade(job_id=active.id, sequence=i, payload=encode(row))
                    for i, row in enumerate(trades, 1)
                )
                db.add_all(
                    ResearchEquity(
                        job_id=active.id,
                        day=date.fromisoformat(row["day"]),
                        equity=row["equity"],
                        drawdown=row["drawdown"],
                    )
                    for row in equity
                )
            active.status, active.error = status, error
            if status == "completed":
                active.progress = 100
