import json
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version

import lightgbm as lgb
import numpy as np
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.brokers.base import IST
from app.core.exceptions import ApiError
from app.ml.contracts import DatasetRequest
from app.ml.evaluation import (
    calibrate,
    chronological,
    inputs,
    logloss,
    scores,
    temperature,
    uncertainty,
)
from app.ml.features import CLASSES, FEATURES, VERSION, prepare
from app.research.contracts import Backtest, Parameters
from app.research.evaluate import enrich
from app.research.simulator import simulate

THREADS = 2
ALGORITHMS = ("majority", "logistic", "xgboost", "lightgbm")
CANDIDATES = {
    "majority": (0,),
    "logistic": (0.1, 1.0, 10.0),
    "xgboost": (2, 3, 4),
    "lightgbm": (7, 15, 31),
}


@dataclass
class Fitted:
    envelope: dict
    importance: np.ndarray
    native: object = None

    def predict(self, x):
        common = self.envelope
        algorithm = common["algorithm"]
        if algorithm == "majority":
            return np.tile(common["prior"], (len(x), 1))
        if algorithm == "logistic":
            z = (x - np.asarray(common["mean"])) / np.asarray(common["scale"])
            logits = z @ np.asarray(common["coef"]).T + np.asarray(common["intercept"])
            exp = np.exp(logits - logits.max(axis=1, keepdims=True))
            return exp / exp.sum(axis=1, keepdims=True)
        if algorithm == "xgboost":
            return self.native.inplace_predict(x)
        return self.native.predict(x, num_threads=THREADS)


def versions():
    return {
        package: version(package)
        for package in ("numpy", "scikit-learn", "xgboost-cpu", "lightgbm")
    }


def fit(algorithm, setting, x, y, seed):
    importance = np.zeros(len(FEATURES))
    counts = np.bincount(y, minlength=3)
    native = None
    envelope = {"algorithm": algorithm, "schema": VERSION, "features": list(FEATURES)}
    if algorithm == "majority":
        envelope["prior"] = ((counts + 1) / (len(y) + 3)).tolist()
    elif algorithm == "logistic":
        mean, scale = x.mean(axis=0), x.std(axis=0)
        scale[scale <= 1e-12] = 1
        classifier = LogisticRegression(
            C=setting, class_weight="balanced", max_iter=600, random_state=seed
        )
        classifier.fit((x - mean) / scale, y)
        envelope.update(
            mean=mean.tolist(),
            scale=scale.tolist(),
            coef=classifier.coef_.tolist(),
            intercept=classifier.intercept_.tolist(),
        )
        importance = np.abs(classifier.coef_).mean(axis=0)
    elif algorithm == "xgboost":
        weights = len(y) / (3 * counts[y])
        native = xgb.train(
            {
                "objective": "multi:softprob",
                "num_class": 3,
                "max_depth": setting,
                "learning_rate": 0.06,
                "tree_method": "hist",
                "device": "cpu",
                "nthread": THREADS,
                "seed": seed,
                "verbosity": 0,
            },
            xgb.DMatrix(x, label=y, weight=weights, nthread=THREADS),
            num_boost_round=65,
        )
        envelope["native"] = native.save_raw(raw_format="json").decode()
        gain = native.get_score(importance_type="gain")
        importance = np.array([gain.get(f"f{i}", 0) for i in range(len(FEATURES))])
    else:
        weights = len(y) / (3 * counts[y])
        native = lgb.train(
            {
                "objective": "multiclass",
                "num_class": 3,
                "num_leaves": setting,
                "learning_rate": 0.06,
                "num_threads": THREADS,
                "seed": seed,
                "verbosity": -1,
                "force_col_wise": True,
                "deterministic": True,
                "min_data_in_leaf": 25,
                "device_type": "cpu",
            },
            lgb.Dataset(x, label=y, weight=weights),
            num_boost_round=65,
        )
        envelope["native"] = native.model_to_string()
        importance = native.feature_importance(importance_type="gain")
    return Fitted(envelope, importance, native)


def serialize(fitted):
    value = json.dumps(fitted.envelope, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return value, sha256(value.encode()).hexdigest()


@lru_cache(maxsize=6)
def restore(artifact, checksum, algorithm):
    if sha256(artifact.encode()).hexdigest() != checksum:
        raise ValueError("Artifact checksum mismatch")
    model = json.loads(artifact)
    if (
        model["algorithm"] != algorithm
        or algorithm not in ALGORITHMS
        or model["schema"] != VERSION
        or model["features"] != list(FEATURES)
    ):
        raise ValueError("Feature schema mismatch")
    native = None
    if algorithm == "xgboost":
        native = xgb.Booster(params={"nthread": THREADS, "device": "cpu"})
        native.load_model(bytearray(model["native"], "utf-8"))
    if algorithm == "lightgbm":
        native = lgb.Booster(model_str=model["native"])
    return Fitted(model, np.zeros(len(FEATURES)), native)


def period(rows):
    return {
        "start": rows[0].point.day.isoformat(),
        "end": rows[-1].point.day.isoformat(),
        "samples": len(rows),
        "sessions": len({row.point.day for row in rows}),
    }


def walk_forward(algorithm, rows, seed, checkpoint):
    calendar = sorted({row.point.day for row in rows})
    result = []
    # Fixed first candidate only. No tuning from a later walk-forward period.
    for ratio in (0.5, 0.7, 0.85):
        end = int(len(calendar) * ratio)
        stop = min(len(calendar), end + max(2, len(calendar) // 8))
        if end + 1 >= stop:
            continue
        cutoff = calendar[end]
        train = [
            row
            for row in rows
            if row.point.day < cutoff and row.target_at.astimezone(IST).date() < cutoff
        ]
        validate = [row for row in rows if calendar[end + 1] <= row.point.day <= calendar[stop - 1]]
        if len(validate) < 20 or len(train) < 60 or {row.label for row in train} != {0, 1, 2}:
            continue
        checkpoint()
        model = fit(algorithm, CANDIDATES[algorithm][0], *inputs(train), seed)
        x, y = inputs(validate)
        result.append(
            {
                "train": period(train),
                "validation": period(validate),
                "uncalibrated": scores(y, model.predict(x)),
            }
        )
    return result


def modeled_research(days, window, test, predictions, checkpoint):
    if len({row.point.day for row in test}) < 10:
        return None
    test_days = {row.point.day for row in test}
    approved_points = {
        row.point.at
        for row, p in zip(test, predictions, strict=True)
        if p.argmax() == 2 and p[2] >= 0.5
    }
    scenario = Backtest.model_validate(
        {
            **window.model_dump(include={"index", "interval", "start", "end"}),
            "strategy": "opening-range",
            "parameters": Parameters(),
        }
    )
    sessions = [
        data
        for data in enrich(days, scenario.parameters.opening_bars, checkpoint)
        if data[0] in test_days
    ]
    keys = (
        "initial_capital",
        "final_capital",
        "net_pnl",
        "total_trades",
        "max_drawdown",
        "charges",
    )
    base = simulate(sessions, scenario, checkpoint, include_ledger=False)
    filtered = simulate(
        sessions,
        scenario,
        checkpoint,
        include_ledger=False,
        entry_filter=approved_points.__contains__,
    )
    return {
        "label": "Modeled underlying-index research on held-out sessions",
        "strategy": "opening-range",
        "signal_filter": "bullish probability >= 0.50",
        "unfiltered": {key: base[key] for key in keys},
        "filtered": {key: filtered[key] for key in keys},
    }


def train(engine, dataset, request, checkpoint, report=lambda *_: None):
    window = DatasetRequest.model_validate(dataset.config)
    _, fingerprint, samples, days = prepare(engine, window, checkpoint)
    if fingerprint != dataset.fingerprint or dataset.feature_schema != VERSION:
        raise ApiError(
            409, "dataset_changed", "Prepare a new dataset after history or schema changes."
        )
    training, selection, calibration, test = chronological(samples)
    x_train, y_train = inputs(training)
    x_select, y_select = inputs(selection)
    x_cal, y_cal = inputs(calibration)
    x_test, y_test = inputs(test)
    bands = np.quantile(x_train, [0.01, 0.99], axis=0)
    if request.algorithm == "all":
        algorithms = ALGORITHMS
    elif request.algorithm == "majority":
        algorithms = ("majority",)
    elif request.algorithm == "logistic":
        algorithms = ("majority", "logistic")
    else:
        algorithms = ("majority", "logistic", request.algorithm)
    output = []
    with threadpool_limits(limits=THREADS):
        for index, name in enumerate(algorithms):
            checkpoint(35 + index * 14)
            report(f"Selecting {name} on the validation segment.")
            chosen = None
            loss = float("inf")
            candidates = []
            for setting in CANDIDATES[name][: request.trials]:
                checkpoint()
                trial = fit(name, setting, x_train, y_train, request.seed)
                score = logloss(y_select, trial.predict(x_select))
                candidates.append({"setting": setting, "log_loss": score})
                if score < loss:
                    chosen, loss, winner = trial, score, setting
            power = calibrate(y_cal, chosen.predict(x_cal))
            chosen.envelope.update(temperature=power, reference=bands.tolist())
            probabilities = temperature(chosen.predict(x_test), power)
            artifact, checksum = serialize(chosen)
            gains = chosen.importance
            regime_metrics = {}
            for regime in sorted({row.point.regime for row in test}):
                mask = np.array([row.point.regime == regime for row in test])
                regime_metrics[regime] = scores(y_test[mask], probabilities[mask])
            result = {
                "metrics": scores(y_test, probabilities),
                "periods": {
                    name: period(rows)
                    for name, rows in zip(
                        ("train", "selection", "calibration", "held_out"),
                        (training, selection, calibration, test),
                        strict=True,
                    )
                },
                "regimes": regime_metrics,
                "uncertainty": uncertainty(test, y_test, probabilities, request.seed),
                "walk_forward": walk_forward(name, training + selection, request.seed, checkpoint),
                "selected_setting": winner,
                "selection_trials": candidates,
                "temperature": power,
                "feature_importance": [
                    {"feature": field, "importance": float(value / gains.sum())}
                    for field, value in zip(FEATURES, gains, strict=True)
                ]
                if gains.sum()
                else [],
                "by_index": {window.index: scores(y_test, probabilities)},
                "by_timeframe": {window.interval: scores(y_test, probabilities)},
                "modeled_research": modeled_research(days, window, test, probabilities, checkpoint),
                "held_out_predictions": [
                    {
                        "candle_at": row.point.at.isoformat(),
                        "target_at": row.target_at.isoformat(),
                        "actual": CLASSES[row.label],
                        "predicted": CLASSES[p.argmax()],
                        "probabilities": dict(zip(CLASSES, p.tolist(), strict=True)),
                    }
                    for row, p in list(zip(test, probabilities, strict=True))[-250:]
                ],
            }
            output.append((name, artifact, checksum, result))
            report(f"{name} evaluated on {len(test)} held-out labels.")
    checkpoint(97)
    return output
