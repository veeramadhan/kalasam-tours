from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.api.dependencies import Authenticated, Database, require_csrf
from app.core.exceptions import ApiError
from app.ml.contracts import ApprovalRequest, DatasetRequest, InferenceRequest, TrainRequest
from app.ml.inference import current_model, inference, response
from app.models import (
    MLApproval,
    MLDataset,
    MLEvaluation,
    MLJobLog,
    MLModel,
    MLPrediction,
    ResearchJob,
)
from app.research.contracts import JobView, Window
from app.research.history import coverage as inspect_coverage
from app.research.jobs import enqueue

router = APIRouter(prefix="/ml", tags=["ML research"])
write = [Depends(require_csrf)]
KINDS = ("ml-dataset", "ml-train")


def owned(db, model, owner, id_):
    row = db.scalar(select(model).where(model.user_id == owner, model.id == id_))
    if row is None:
        raise ApiError(404, "ml_resource_missing", "ML research resource was not found.")
    return row


def dataset_view(item):
    return {
        "id": item.id,
        "job_id": item.job_id,
        "created_at": item.created_at,
        "config": item.config,
        "coverage": item.coverage,
        "fingerprint": item.fingerprint,
        "feature_schema": item.feature_schema,
    }


def model_view(item):
    return {
        "id": item.id,
        "dataset_id": item.dataset_id,
        "created_at": item.created_at,
        "index": item.symbol,
        "interval": item.interval,
        "horizon": item.horizon,
        "feature_schema": item.feature_schema,
        "algorithm": item.algorithm,
        "status": item.status,
        "config": item.config,
        "library_versions": item.library_versions,
        "checksum": item.checksum,
    }


def lookup_job(db, owner, job_id, lock=False):
    query = select(ResearchJob).where(
        ResearchJob.user_id == owner, ResearchJob.id == job_id, ResearchJob.kind.in_(KINDS)
    )
    result = db.scalar(query.with_for_update() if lock else query)
    if result is None:
        raise ApiError(404, "ml_resource_missing", "ML research job was not found.")
    return result


@router.get("/coverage")
def coverage(window: Annotated[Window, Query()], db: Database, active: Authenticated):
    report = inspect_coverage(db, window)
    return {
        "window": window,
        "complete_sessions": sum(row.status == "complete" for row in report.values()),
        "closed_days": sum(row.status == "closed" for row in report.values()),
        "unsynced_days": (window.end - window.start).days + 1 - len(report),
        "incomplete_days": sum(row.status not in ("complete", "closed") for row in report.values()),
        "missing_candles": sum(row.missing for row in report.values()),
        "duplicate_candles": sum(row.duplicates for row in report.values()),
    }


@router.get("/datasets")
def datasets(db: Database, active: Authenticated):
    return [
        dataset_view(item)
        for item in db.scalars(
            select(MLDataset)
            .where(
                MLDataset.user_id == active.user.id,
            )
            .order_by(MLDataset.created_at.desc())
            .limit(30)
        )
    ]


@router.post("/datasets", dependencies=write, status_code=202)
def prepare(body: DatasetRequest, db: Database, active: Authenticated) -> JobView:
    return JobView.model_validate(
        enqueue(db, active.user.id, "ml-dataset", body.model_dump(mode="json"))
    )


@router.post("/train", dependencies=write, status_code=202)
def train(body: TrainRequest, db: Database, active: Authenticated) -> JobView:
    owned(db, MLDataset, active.user.id, body.dataset_id)
    return JobView.model_validate(
        enqueue(db, active.user.id, "ml-train", body.model_dump(mode="json"))
    )


@router.get("/jobs")
def jobs(db: Database, active: Authenticated) -> list[JobView]:
    return [
        JobView.model_validate(row)
        for row in db.scalars(
            select(ResearchJob)
            .where(
                ResearchJob.user_id == active.user.id,
                ResearchJob.kind.in_(KINDS),
            )
            .order_by(ResearchJob.created_at.desc())
            .limit(30)
        )
    ]


@router.get("/jobs/{job_id}")
def status(job_id: UUID, db: Database, active: Authenticated):
    job = lookup_job(db, active.user.id, job_id)
    logs = db.scalars(
        select(MLJobLog).where(MLJobLog.job_id == job.id).order_by(MLJobLog.created_at)
    )
    return {
        "job": JobView.model_validate(job),
        "logs": [{"created_at": item.created_at, "message": item.message} for item in logs],
    }


@router.post("/jobs/{job_id}/cancel", dependencies=write)
def cancel(job_id: UUID, db: Database, active: Authenticated) -> JobView:
    job = lookup_job(db, active.user.id, job_id, lock=True)
    if job.status in ("queued", "running"):
        job.cancel_requested = True
        if job.status == "queued":
            job.status = "cancelled"
    view = JobView.model_validate(job)
    db.commit()
    return view


@router.get("/models")
def models(db: Database, active: Authenticated):
    return [
        model_view(row)
        for row in db.scalars(
            select(MLModel)
            .where(
                MLModel.user_id == active.user.id,
            )
            .order_by(MLModel.created_at.desc(), MLModel.algorithm)
            .limit(40)
        )
    ]


@router.get("/models/{model_id}/evaluation")
def evaluation(model_id: UUID, db: Database, active: Authenticated):
    model = owned(db, MLModel, active.user.id, model_id)
    return db.get(MLEvaluation, model.id).payload


@router.get("/comparison")
def comparison(dataset_id: UUID, db: Database, active: Authenticated):
    owned(db, MLDataset, active.user.id, dataset_id)
    return [
        {
            "model": model_view(model),
            "metrics": evaluation.payload["metrics"],
            "held_out": evaluation.payload["periods"]["held_out"],
        }
        for model, evaluation in db.execute(
            select(MLModel, MLEvaluation)
            .join(
                MLEvaluation,
                MLEvaluation.model_id == MLModel.id,
            )
            .where(MLModel.user_id == active.user.id, MLModel.dataset_id == dataset_id)
            .order_by(MLModel.created_at.desc(), MLModel.algorithm)
            .limit(40)
        )
    ]


def change(db, owner, model_id, approve, reason):
    db.execute(text("SELECT pg_advisory_xact_lock(503199)"))
    model = owned(db, MLModel, owner, model_id)
    desired = "approved" if approve else "inactive"
    if model.status == desired:
        return model_view(model)
    if approve:
        previous = current_model(
            db,
            owner,
            InferenceRequest(
                index=model.symbol,
                interval=model.interval,
                horizon=model.horizon,
            ),
        )
        if previous:
            previous.status = "inactive"
            db.add(
                MLApproval(
                    user_id=owner,
                    model_id=previous.id,
                    action="replaced",
                    reason="Superseded by explicit approval.",
                )
            )
            db.flush()
    model.status = desired
    db.add(
        MLApproval(
            user_id=owner,
            model_id=model.id,
            action="approved" if approve else "deactivated",
            reason=reason,
        )
    )
    view = model_view(model)
    db.commit()
    return view


@router.post("/models/{model_id}/approve", dependencies=write)
def approve(model_id: UUID, body: ApprovalRequest, db: Database, active: Authenticated):
    return change(db, active.user.id, model_id, True, body.reason.strip())


@router.post("/models/{model_id}/deactivate", dependencies=write)
def deactivate(model_id: UUID, body: ApprovalRequest, db: Database, active: Authenticated):
    return change(db, active.user.id, model_id, False, body.reason.strip())


def infer(request, db, owner, scope, *, persist=False):
    model = current_model(db, owner, scope)
    state = request.app.state
    result = inference(
        state.engine, state.market.candle_data, scope, model, enabled=state.enable_ml_inference
    )
    if result["status"] == "available":
        # Cross-check the approval after the provider round trip.
        db.execute(text("SELECT pg_advisory_xact_lock_shared(503199)"))
        active = current_model(db, owner, scope)
        if active is None or active.id != model.id:
            return response(
                scope,
                datetime.fromisoformat(result["predicted_at"]),
                "unavailable",
                "approval_changed",
            )
        if persist:
            stmt = insert(MLPrediction).values(
                model_id=model.id,
                candle_at=datetime.fromisoformat(result["candle_at"]),
                threshold_bps=scope.threshold_bps,
                payload=result,
            )
            db.execute(stmt.on_conflict_do_nothing(constraint="uq_ml_prediction_candle"))
            db.commit()
    return result


@router.get("/signal")
def signal(
    scope: Annotated[InferenceRequest, Query()],
    request: Request,
    db: Database,
    active: Authenticated,
):
    return infer(request, db, active.user.id, scope)


@router.post("/inference", dependencies=write)
def predict(body: InferenceRequest, request: Request, db: Database, active: Authenticated):
    return infer(request, db, active.user.id, body, persist=True)


@router.get("/predictions")
def predictions(db: Database, active: Authenticated):
    return db.scalars(
        select(MLPrediction.payload)
        .join(MLModel)
        .where(
            MLModel.user_id == active.user.id,
        )
        .order_by(MLPrediction.candle_at.desc())
        .limit(100)
    ).all()
