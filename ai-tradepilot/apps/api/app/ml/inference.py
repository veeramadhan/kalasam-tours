from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.brokers.base import IST, MINUTES, ProviderError
from app.ml.features import CLASSES, FEATURES, VERSION, input_snapshot, point_sessions
from app.models import MLModel
from app.research.contracts import Window
from app.research.history import grid

LAG = 180
LIMITATIONS = [
    "Underlying-index movement research only.",
    "Calibrated probabilities estimate class frequencies. Profitability is unknown.",
    "Research approval does not provide execution permission.",
]


def current_model(db, owner, request):
    return db.scalar(
        select(MLModel).where(
            MLModel.user_id == owner,
            MLModel.status == "approved",
            MLModel.symbol == request.index,
            MLModel.interval == request.interval,
            MLModel.horizon == request.horizon,
        )
    )


def response(request, now, status, code, model=None, **details):
    return {
        "status": status,
        "code": code,
        "index": request.index,
        "interval": request.interval,
        "horizon": request.horizon,
        "model_id": str(model.id) if model else None,
        "algorithm": model.algorithm if model else None,
        "predicted_at": now.isoformat(),
        "candle_at": None,
        "completed_at": None,
        "age_seconds": None,
        "feature_count": 0,
        "required_features": len(FEATURES),
        "regime": None,
        "probabilities": None,
        "predicted": None,
        "limitations": LIMITATIONS,
        **details,
    }


def classify(request, model, points, now):
    if model.feature_schema != VERSION:
        return response(request, now, "unavailable", "feature_schema_mismatch", model)
    point = points[-1]
    timing = {
        "candle_at": point.at.isoformat(),
        "completed_at": point.completed_at.isoformat(),
        "age_seconds": int((now - point.completed_at).total_seconds()),
        "regime": point.regime,
    }
    if not 0 <= timing["age_seconds"] <= MINUTES[request.interval] * 60 + LAG:
        return response(request, now, "abstain", "stale_candle", model, **timing)
    if point.vector is None:
        return response(request, now, "abstain", "features_missing_or_warmup", model, **timing)
    timing["feature_count"] = len(point.vector)
    # Only runtimes that evaluate models install these native dependencies.
    try:
        import numpy as np

        from app.ml.evaluation import temperature
        from app.ml.training import restore
    except (ImportError, OSError):
        return response(request, now, "unavailable", "model_runtime_unavailable", model, **timing)
    try:
        fitted = restore(model.artifact, model.checksum, model.algorithm)
        lower, upper = np.asarray(fitted.envelope["reference"])
        width = np.maximum(upper - lower, 1e-10)
        current = np.asarray(point.vector)
        outside = ((current < lower - width) | (current > upper + width)).mean()
        recent = np.asarray([item.vector for item in points[-100:] if item.vector is not None])
        shift = (
            len(recent) >= 30
            and (((recent < lower) | (recent > upper)).mean(axis=0) > 0.25).mean() >= 0.25
        )
        if outside >= 0.20 or shift:
            return response(request, now, "abstain", "distribution_drift", model, **timing)
        probabilities = temperature(
            fitted.predict(current[None, :]), fitted.envelope["temperature"]
        )[0]
        if len(probabilities) != 3 or not np.isfinite(probabilities).all():
            raise ValueError("Invalid model probabilities")
    except (ArithmeticError, KeyError, TypeError, ValueError, RuntimeError):
        return response(request, now, "unavailable", "artifact_unavailable", model, **timing)
    if probabilities.max() * 10000 < request.threshold_bps:
        return response(request, now, "abstain", "low_confidence", model, **timing)
    return response(
        request,
        now,
        "available",
        None,
        model,
        probabilities=dict(zip(CLASSES, probabilities.tolist(), strict=True)),
        predicted=CLASSES[probabilities.argmax()],
        **timing,
    )


def inference(
    engine, candle_data, request, model, now=None, *, snapshot=None, capture=None, enabled=True
):
    now = now or datetime.now(UTC)
    if not enabled:
        return response(request, now, "unavailable", "model_runtime_unavailable", model)
    if model is None:
        return response(request, now, "unavailable", "no_approved_model")
    if model.feature_schema != VERSION:
        return response(request, now, "unavailable", "feature_schema_mismatch", model)
    provider = candle_data.provider
    if provider.source != "upstox":
        return response(request, now, "unavailable", "real_candles_unavailable", model)
    day = now.astimezone(IST).date()
    try:
        windows = provider.session_windows(now, "NSE")
        if len(windows) != 1 or not windows[0][0] <= now < windows[0][1]:
            return response(request, now, "abstain", "session_closed", model)
        expected = grid([[stamp.isoformat() for stamp in windows[0]]], request.interval)
        finished = {stamp: end for stamp, end in expected.items() if end <= now}
        if not finished:
            return response(request, now, "abstain", "no_completed_candle", model)
        if snapshot is None:
            snapshot = candle_data.snapshot(request.index, request.interval, now)
    except ProviderError:
        return response(request, now, "unavailable", "market_data_unavailable", model)
    current = [bar for bar in snapshot.candles if bar.observed_at.astimezone(IST).date() == day]
    if snapshot.freshness != "latest_completed" or not current:
        if snapshot.error:
            return response(request, now, "unavailable", "market_data_unavailable", model)
        return response(request, now, "abstain", "stale_candle", model)
    if [bar.observed_at for bar in current] != list(finished):
        return response(request, now, "abstain", "incomplete_session", model)
    window = Window(
        index=request.index,
        interval=request.interval,
        start=day - timedelta(days=80),
        end=day - timedelta(days=1),
    )
    history, excluded, fingerprint, schedule = input_snapshot(engine, window)
    if capture is not None:
        capture(window, history, excluded, fingerprint, schedule)
    boundary = not history or any(item["day"] > history[-1][0].isoformat() for item in excluded)
    slots = [stamp for stamp in expected if stamp > current[-1].observed_at]
    if len(slots) < request.horizon:
        return response(request, now, "abstain", "horizon_exceeds_session", model)
    schedule[day] = windows[0]
    history.append((day, current, boundary))
    points = [
        point
        for _, _, group in point_sessions(history, request.interval, schedule)
        for point in group
    ]
    return classify(request, model, points, now)
