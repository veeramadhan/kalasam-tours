import numpy as np
from sklearn.metrics import confusion_matrix

from app.core.exceptions import ApiError
from app.ml.features import CLASSES


def chronological(samples):
    dates = sorted({row.point.day for row in samples})
    n = len(dates)
    a, b, c = n * 6 // 10, n * 7 // 10, n * 8 // 10
    parts = (dates[:a], dates[a + 1 : b], dates[b + 1 : c], dates[c + 1 :])
    if not all(parts):
        raise ApiError(
            409, "insufficient_partitions", "Too few distinct label sessions for evaluation."
        )
    result = []
    for i, days in enumerate(parts):
        allowed = set(days)
        cutoff = (
            next(
                (row.point.completed_at for row in samples if row.point.day >= dates[(a, b, c)[i]]),
                None,
            )
            if i < 3
            else None
        )
        result.append(
            [
                row
                for row in samples
                if row.point.day in allowed and (cutoff is None or row.target_at < cutoff)
            ]
        )
    if len(result[0]) < 60 or min(map(len, result[1:])) < 20:
        raise ApiError(
            409, "insufficient_partitions", "Too few labels in one chronological period."
        )
    if set(row.label for row in result[0]) != {0, 1, 2}:
        raise ApiError(
            409, "missing_training_class", "Training needs examples of all three classes."
        )
    if set(row.label for row in result[2]) != {0, 1, 2}:
        raise ApiError(409, "missing_calibration_class", "Calibration needs all three classes.")
    return result


def inputs(rows):
    return np.asarray([row.point.vector for row in rows]), np.asarray([row.label for row in rows])


def logloss(y, p):
    return float(-np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1)).mean())


def temperature(probabilities, power):
    logits = np.log(np.clip(probabilities, 1e-12, 1)) / power
    exp = np.exp(logits - logits.max(axis=1, keepdims=True))
    return exp / exp.sum(axis=1, keepdims=True)


def calibrate(y, p):
    candidates = (0.65, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0)
    return min(candidates, key=lambda value: logloss(y, temperature(p, value)))


def scores(y, p):
    predicted = p.argmax(axis=1)
    matrix = confusion_matrix(y, predicted, labels=[0, 1, 2])
    correct = np.diag(matrix)
    support = matrix.sum(axis=1)
    classified = matrix.sum(axis=0)
    precision = np.divide(correct, classified, out=np.zeros(3), where=classified > 0)
    recall = np.divide(correct, support, out=np.zeros(3), where=support > 0)
    f1 = np.divide(
        2 * precision * recall, precision + recall, out=np.zeros(3), where=precision + recall > 0
    )
    confident = p.max(axis=1) >= 0.5
    bins = []
    for index in range(10):
        cutoff = p.max(axis=1)
        mask = (cutoff >= index / 10) & (
            (cutoff < (index + 1) / 10) if index < 9 else (cutoff <= 1)
        )
        if mask.any():
            bins.append(
                {
                    "confidence": float(cutoff[mask].mean()),
                    "count": int(mask.sum()),
                    "accuracy": float((predicted[mask] == y[mask]).mean()),
                }
            )
    return {
        "samples": len(y),
        "accuracy": float((predicted == y).mean()),
        "balanced_accuracy": float(recall[support > 0].mean()),
        "macro_f1": float(f1.mean()),
        "log_loss": logloss(y, p),
        "brier": float(((p - np.eye(3)[y]) ** 2).sum(axis=1).mean()),
        "confusion": matrix.tolist(),
        "calibration": bins,
        "coverage_at_50": float(confident.mean()),
        "accuracy_at_50": float((predicted[confident] == y[confident]).mean())
        if confident.any()
        else None,
        "classes": {
            label: {
                "support": int(support[i]),
                "precision": float(precision[i]) if classified[i] else None,
                "recall": float(recall[i]) if support[i] else None,
            }
            for i, label in enumerate(CLASSES)
        },
    }


def uncertainty(rows, y, p, seed):
    days = np.array([row.point.day.toordinal() for row in rows])
    calendar = np.unique(days)
    if len(calendar) < 10:
        return None
    # Moving blocks of five consecutive observed sessions retain intraday dependence
    # and some short-lived across-session correlation.
    blocks = [np.flatnonzero(np.isin(days, calendar[i : i + 5])) for i in range(len(calendar) - 4)]
    rng = np.random.default_rng(seed)
    correct = p.argmax(axis=1) == y
    results = []
    for _ in range(250):
        choices = rng.integers(0, len(blocks), size=(len(calendar) + 4) // 5)
        results.append(correct[np.concatenate([blocks[i] for i in choices])].mean())
    return {
        "accuracy_95": np.quantile(results, [0.025, 0.975]).tolist(),
        "session_count": len(calendar),
        "block_sessions": 5,
        "resamples": 250,
    }
