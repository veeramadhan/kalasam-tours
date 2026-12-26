from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.ml.contracts import DatasetRequest, TrainRequest
from app.ml.features import VERSION, prepare
from app.ml.training import train, versions
from app.models import MLDataset, MLEvaluation, MLJobLog, MLModel
from app.research.history import coverage, download


def log(engine, job_id, message):
    with Session(engine) as db, db.begin():
        count = db.scalar(
            select(func.count()).select_from(MLJobLog).where(MLJobLog.job_id == job_id)
        )
        if count < 100:
            db.add(MLJobLog(job_id=job_id, message=message))


def execute(engine, provider, job, checkpoint):
    if job.kind == "ml-dataset":
        request = DatasetRequest.model_validate(job.config)
        with Session(engine) as db:
            known = coverage(db, request)
        total = (request.end - request.start).days + 1
        if len(known) < total or any(row.status == "incomplete" for row in known.values()):
            log(engine, job.id, "Synchronizing missing historical sessions from Upstox.")
            download(
                engine,
                provider,
                request,
                lambda progress=None: checkpoint(
                    None if progress is None else progress * 25 // 100
                ),
            )
        metadata, fingerprint, _, _ = prepare(engine, request, checkpoint)
        checkpoint(97)
        return MLDataset(
            user_id=job.user_id,
            job_id=job.id,
            config=job.config,
            coverage=metadata,
            fingerprint=fingerprint,
            feature_schema=VERSION,
        )
    request = TrainRequest.model_validate(job.config)
    with Session(engine) as db:
        dataset = db.get(MLDataset, request.dataset_id)
        if not dataset or dataset.user_id != job.user_id:
            raise ApiError(404, "dataset_missing", "The training dataset was not found.")
    outputs = train(
        engine, dataset, request, checkpoint, lambda message: log(engine, job.id, message)
    )
    return dataset, outputs


def persist(db, active, result):
    if active.kind == "ml-dataset":
        db.add(result)
        return
    dataset, outputs = result
    versions_used = versions()
    for algorithm, artifact, checksum, evaluation in outputs:
        model = MLModel(
            user_id=active.user_id,
            dataset_id=dataset.id,
            job_id=active.id,
            algorithm=algorithm,
            symbol=dataset.config["index"],
            interval=dataset.config["interval"],
            horizon=dataset.config["horizon"],
            feature_schema=VERSION,
            status="draft",
            config={
                **active.config,
                "dataset": dataset.config,
                "dataset_fingerprint": dataset.fingerprint,
            },
            library_versions=versions_used,
            checksum=checksum,
            artifact=artifact,
        )
        db.add(model)
        db.flush()
        db.add(
            MLEvaluation(
                model_id=model.id,
                payload=jsonable_encoder(evaluation, custom_encoder={Decimal: str}),
            )
        )
