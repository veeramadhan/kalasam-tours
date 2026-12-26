from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import func, select, text

from app.brokers.base import IST
from app.core.exceptions import ApiError
from app.ml.contracts import DatasetRequest, InferenceRequest, TrainRequest
from app.ml.evaluation import calibrate, chronological, logloss, scores, temperature, uncertainty
from app.ml.features import FEATURES, VERSION, Point, Sample, point_sessions, prepare, targets
from app.ml.inference import classify, inference
from app.ml.training import ALGORITHMS, CANDIDATES, fit, restore, serialize
from app.models import MLApproval, MLDataset, MLEvaluation, MLModel, PaperLedger, ResearchJob
from app.research.jobs import ResearchWorker
from tests.test_phase2 import login

BASE = "/api/v1/ml"
D = Decimal
START = date(2025, 7, 1)


def fixture_rows():
    rng = np.random.default_rng(42)
    rows = []
    for offset in range(70):
        day = START + timedelta(days=offset)
        base = datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=15)
        for i in range(12):
            vector = rng.normal(size=len(FEATURES))
            label = int(np.digitize(vector[0] - vector[1], [-0.5, 0.5]))
            start = base + timedelta(minutes=15 * i)
            close = start + timedelta(minutes=15)
            rows.append(
                Sample(
                    Point(start, close, day, tuple(vector), "test", 0.01),
                    close + timedelta(minutes=45),
                    label,
                )
            )
    return rows


def request(**updates):
    return DatasetRequest(
        **dict(
            index="nifty", interval="15m", start=START, end=START + timedelta(days=69), **updates
        )
    )


def test_history_validation_and_resource_limits(migrated_db):
    _, engine, _ = migrated_db
    with pytest.raises(ApiError) as error:
        prepare(engine, request(), lambda *args: None)
    assert error.value.code == "insufficient_sessions"
    with pytest.raises(ValueError):
        DatasetRequest(index="nifty", interval="15m", start="2023-01-01", end="2024-03-01")
    with pytest.raises(ValueError):
        TrainRequest(dataset_id=uuid4(), trials=4)


def test_features_targets_boundaries_and_no_lookahead():
    sessions, schedule = [], {}
    for offset in range(12):
        day = START + timedelta(days=offset)
        start = datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=15)
        schedule[day] = start, start + timedelta(minutes=375)
        bars = []
        for i in range(25):
            price = D(100 + offset + i)
            bars.append(
                SimpleNamespace(
                    observed_at=start + timedelta(minutes=15 * i),
                    open=price,
                    high=price + 2,
                    low=price - 2,
                    close=price + 1,
                    volume=0,
                )
            )
        sessions.append((day, bars, False))
    enriched = list(point_sessions(sessions, "15m", schedule))
    assert all(point.vector is None for _, _, group in enriched[:7] for point in group)
    final = enriched[-1][2][-1]
    assert len(final.vector) == len(FEATURES)
    assert final.vector[FEATURES.index("session_progress")] == 1
    assert final.vector[FEATURES.index("minute_of_day")] == 930
    bars = sessions[-1][1]
    assert np.isclose(final.vector[0], float(bars[-1].close / bars[-2].close - 1))
    prefix = list(point_sessions(sessions[:-1], "15m", schedule))
    assert prefix == enriched[:-1]
    past = enriched[-1][2][20]
    bars[-1].high, bars[-1].close = D(10000), D(10000)
    assert list(point_sessions(sessions, "15m", schedule))[-1][2][20] == past
    for horizon in (1, 3, 5):
        labels = list(targets(enriched, request(horizon=horizon)))
        assert labels and all(
            row.target_at.astimezone(IST).date() == row.point.day for row in labels
        )
        assert all(row.target_at > row.point.completed_at for row in labels)


def test_purge_and_embargo_on_chronological_periods():
    samples = fixture_rows()
    embargo_day = START + timedelta(days=42)
    before = START + timedelta(days=41)
    bad = Sample(
        next(row.point for row in samples if row.point.day == before),
        next(row.point.completed_at for row in samples if row.point.day == embargo_day),
        1,
    )
    train, select_, calibration, test = chronological(
        sorted(samples + [bad], key=lambda row: row.point.at)
    )
    assert bad not in train and all(row.point.day != embargo_day for row in select_)
    for earlier, later in zip(
        [train, select_, calibration], [select_, calibration, test], strict=True
    ):
        assert max(row.target_at for row in earlier) < min(row.point.completed_at for row in later)
        assert (later[0].point.day - earlier[-1].point.day).days >= 2


@pytest.mark.parametrize("algorithm", ALGORITHMS)
def test_serialization_reproducibility_and_integrity(algorithm):
    rows = fixture_rows()[:240]
    x = np.array([row.point.vector for row in rows])
    y = np.array([row.label for row in rows])
    a = fit(algorithm, CANDIDATES[algorithm][0], x, y, 42)
    b = fit(algorithm, CANDIDATES[algorithm][0], x, y, 42)
    data, checksum = serialize(a)
    assert np.allclose(a.predict(x), b.predict(x))
    assert np.allclose(a.predict(x), restore(data, checksum, algorithm).predict(x))
    with pytest.raises(ValueError, match="checksum"):
        restore(data + " ", checksum, algorithm)


def test_metrics_and_calibration_comparison():
    y = np.array([0, 1, 2, 0])
    p = np.array([[0.8, 0.1, 0.1], [0.1, 0.8, 0.1], [0.6, 0.25, 0.15], [0.8, 0.1, 0.1]])
    outcome = scores(y, p)
    assert outcome["accuracy"] == 0.75
    assert np.isclose(outcome["balanced_accuracy"], 2 / 3)
    assert outcome["confusion"] == [[2, 0, 0], [0, 1, 0], [1, 0, 0]]
    assert outcome["classes"]["bullish"]["precision"] is None
    scaled = temperature(p, calibrate(y, p))
    assert np.allclose(scaled.sum(axis=1), 1)
    assert logloss(y, scaled) <= logloss(y, p)
    assert uncertainty(fixture_rows()[:4], y, p, 42) is None


def sample_model():
    rows = fixture_rows()[:240]
    arrays = np.array([row.point.vector for row in rows])
    labels = np.array([row.label for row in rows])
    fitted = fit("majority", 0, arrays, labels, 42)
    fitted.envelope.update(temperature=1, reference=[[-100] * len(FEATURES), [100] * len(FEATURES)])
    artifact, checksum = serialize(fitted)
    return SimpleNamespace(
        id=uuid4(),
        algorithm="majority",
        feature_schema=VERSION,
        artifact=artifact,
        checksum=checksum,
    )


def test_stale_missing_features_incompatible_and_confidence():
    model = sample_model()
    point = fixture_rows()[0].point
    low = InferenceRequest(threshold_bps=10000)
    assert classify(low, model, [point], point.completed_at)["code"] == "low_confidence"
    age = point.completed_at + timedelta(hours=3)
    assert classify(low, model, [point], age)["code"] == "stale_candle"
    blank = Point(point.at, point.completed_at, point.day, None, "test", 0)
    assert classify(low, model, [blank], point.completed_at)["code"] == "features_missing_or_warmup"
    anomaly = Point(point.at, point.completed_at, point.day, (1e9,) * len(FEATURES), "test", 0)
    assert classify(low, model, [anomaly], point.completed_at)["code"] == "distribution_drift"
    model.feature_schema = VERSION + 1
    assert classify(low, model, [point], point.completed_at)["code"] == "feature_schema_mismatch"
    assert inference(None, None, low, None)["code"] == "no_approved_model"


def test_private_approval_registry_jobs_and_paper_isolation(api, database):
    client, settings = api
    assert client.get(f"{BASE}/models").status_code == 401
    token = login(client, settings).json()["csrf_token"]
    headers = {"Origin": settings.frontend_origin, "X-CSRF-Token": token}
    start = client.get("/api/v1/accounts/paper/summary").json()
    assert start["cash_balance"] == "10000.00" and not start["execution_depth_supported"]
    assert client.get(f"{BASE}/signal").json()["code"] == "no_approved_model"
    payload = request().model_dump(mode="json")
    assert client.post(f"{BASE}/datasets", json=payload).status_code == 403
    created = client.post(f"{BASE}/datasets", json=payload, headers=headers)
    assert created.status_code == 202, created.text
    prepare_id = created.json()["id"]
    assert client.get("/api/v1/research/jobs").json() == []
    assert client.get(f"{BASE}/jobs/{prepare_id}").json()["job"]["status"] == "queued"
    assert (
        client.post(f"{BASE}/jobs/{prepare_id}/cancel", headers=headers).json()["status"]
        == "cancelled"
    )

    owner = database.scalar(select(ResearchJob.user_id))
    setup = ResearchJob(
        user_id=owner,
        kind="ml-dataset",
        status="completed",
        config=payload,
        progress=100,
        cancel_requested=False,
    )
    database.add(setup)
    database.flush()
    dataset = MLDataset(
        user_id=owner,
        job_id=setup.id,
        config=payload,
        coverage={},
        fingerprint=sha256(b"test").hexdigest(),
        feature_schema=VERSION,
    )
    database.add(dataset)
    database.commit()
    queued = client.post(f"{BASE}/train", headers=headers, json={"dataset_id": str(dataset.id)})
    assert queued.status_code == 202
    jid = queued.json()["id"]
    assert client.post(f"{BASE}/jobs/{jid}/cancel", headers=headers).json()["status"] == "cancelled"
    database.execute(text("UPDATE research_jobs SET status='running' WHERE id=:id"), {"id": jid})
    database.commit()
    assert not ResearchWorker(database.bind, None).run_once()
    assert client.get(f"{BASE}/jobs/{jid}").json()["job"]["status"] == "cancelled"

    trusted = sample_model()
    model = MLModel(
        user_id=owner,
        dataset_id=dataset.id,
        job_id=jid,
        algorithm="majority",
        symbol="nifty",
        interval="15m",
        horizon=3,
        feature_schema=VERSION,
        status="draft",
        checksum=trusted.checksum,
        artifact=trusted.artifact,
        config={},
        library_versions={},
    )
    database.add(model)
    database.flush()
    database.add(MLEvaluation(model_id=model.id, payload={}))
    database.commit()
    route = f"{BASE}/models/{model.id}"
    assert client.get(f"{BASE}/models").json()[0]["status"] == "draft"
    assert "artifact" not in client.get(f"{BASE}/models").json()[0]
    assert client.post(f"{route}/approve", json={"reason": "review"}).status_code == 403
    assert (
        client.post(f"{route}/approve", headers=headers, json={"reason": "review"}).json()["status"]
        == "approved"
    )
    assert client.get(f"{BASE}/signal").json()["code"] == "real_candles_unavailable"
    assert (
        client.post(
            f"{route}/deactivate", headers=headers, json={"reason": "review finished"}
        ).json()["status"]
        == "inactive"
    )
    assert client.get(f"{BASE}/signal").json()["code"] == "no_approved_model"
    assert database.scalar(select(func.count()).select_from(MLApproval)) == 2
    assert database.scalar(select(func.count()).select_from(PaperLedger)) == 1
    assert client.get("/api/v1/accounts/paper/summary").json() == start
