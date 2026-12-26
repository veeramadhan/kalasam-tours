from collections import defaultdict
from decimal import Decimal
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.base import IST
from app.core.exceptions import ApiError
from app.models import ResearchSession
from app.research.history import bar_query, coverage, dates, grid
from app.research.indicators import features
from app.research.simulator import simulate
from app.research.strategies import STRATEGIES


def snapshot(engine, config):
    with Session(engine) as db:
        reports = coverage(db, config)
        sessions = {
            row.day: row.windows
            for row in db.scalars(
                select(ResearchSession).where(ResearchSession.day.between(config.start, config.end))
            )
        }
        grouped = defaultdict(list)
        for bar in db.scalars(bar_query(config)):
            grouped[bar.observed_at.astimezone(IST).date()].append(bar)
    days, warnings = [], []
    digest = sha256()
    boundary = False
    for day in dates(config.start, config.end):
        report = reports.get(day)
        if report and report.status == "closed":
            continue
        bars = grouped[day]
        expected = grid(sessions.get(day, []), config.interval)
        if (
            not report
            or report.status != "complete"
            or not expected
            or set(expected) != {bar.observed_at for bar in bars}
        ):
            warnings.append(
                {"day": day.isoformat(), "code": report.status if report else "unsynced"}
            )
            boundary = True
            continue
        for bar in bars:
            row = (
                bar.observed_at.isoformat(),
                str(bar.open),
                str(bar.high),
                str(bar.low),
                str(bar.close),
                bar.volume,
            )
            digest.update(repr(row).encode())
        digest.update(repr(tuple(expected.values())).encode())
        digest.update(b"gap" if boundary else b"continuous")
        days.append((day, bars, boundary))
        boundary = False
    return days, warnings, digest.hexdigest()


def enrich(days, opening_bars, checkpoint):
    chunk = []
    result = []
    for day, bars, boundary in days:
        checkpoint()
        if boundary and chunk:
            result.extend(features(chunk, opening_bars))
            chunk = []
        chunk.append((day, bars))
    return result + list(features(chunk, opening_bars))


def concise(result):
    return {
        key: value
        for key, value in result.items()
        if key not in ("daily", "monthly", "trades", "equity")
    }


def evaluate(engine, config, checkpoint):
    days, quality, fingerprint = snapshot(engine, config)
    if len(days) < 10:
        raise ApiError(
            409, "insufficient_history", "Synchronize at least ten complete trading sessions."
        )
    if config.strategy == "vwap" and not any(
        all(bar.volume and bar.volume > 0 for bar in bars) for _, bars, _ in days
    ):
        raise ApiError(409, "volume_unavailable", "VWAP requires actual positive traded volume.")
    count = len(days)
    split_a = count * 6 // 10
    split_b = count * 8 // 10
    base = enrich(days, config.parameters.opening_bars, checkpoint)

    def run(data, scenario=config, ledger=False):
        return simulate(data, scenario, checkpoint, include_ledger=ledger)

    def slice_report(label, data, scenario=config):
        return {
            "label": label,
            "start": data[0][0].isoformat(),
            "end": data[-1][0].isoformat(),
            "metrics": concise(run(data, scenario)),
        }

    segments = [
        slice_report("Training", base[:split_a]),
        slice_report("Validation", base[split_a:split_b]),
    ]
    full = run(base[split_b:], ledger=True)
    segments.append(
        {
            "label": "Held-out test",
            "start": base[split_b][0].isoformat(),
            "end": base[-1][0].isoformat(),
            "metrics": concise(full),
        }
    )
    checkpoint(35)

    # Anchored chronological walk-forward windows stay strictly before the final holdout.
    warm_end = max(2, split_a // 2)
    width = max(1, (split_b - warm_end + 2) // 3)
    walk = []
    for start in range(warm_end, split_b, width):
        report = slice_report("Walk-forward validation", base[start : min(start + width, split_b)])
        report.update(train_start=base[0][0].isoformat(), train_end=base[start - 1][0].isoformat())
        walk.append(report)

    sensitivity = []
    for factor in (Decimal("0.75"), Decimal("1.25")):
        value = max(Decimal(".25"), min(Decimal("5"), config.parameters.stop_atr * factor))
        params = config.parameters.model_copy(update={"stop_atr": value})
        scenarios = (
            ("ATR stop", value, config.model_copy(update={"parameters": params})),
            (
                "Charges",
                int(config.charges_bps * factor) + int(factor > 1),
                config.model_copy(
                    update={"charges_bps": int(config.charges_bps * factor) + int(factor > 1)}
                ),
            ),
            (
                "Slippage",
                int(config.slippage_bps * factor) + int(factor > 1),
                config.model_copy(
                    update={"slippage_bps": int(config.slippage_bps * factor) + int(factor > 1)}
                ),
            ),
        )
        for field, setting, scenario in scenarios:
            sensitivity.append(
                {
                    "parameter": field,
                    "value": setting,
                    "metrics": concise(run(base[split_a:split_b], scenario)),
                }
            )
    checkpoint(70)
    comparison = [
        slice_report(name, base[split_a:split_b], config.model_copy(update={"strategy": name}))
        for name in STRATEGIES
        if name != "vwap"
        or any(all(bar.volume and bar.volume > 0 for bar in bars) for _, bars, _ in days)
    ]
    checkpoint(95)
    return {
        "metrics": concise(full),
        "daily": full["daily"],
        "monthly": full["monthly"],
        "trades": full["trades"],
        "equity": full["equity"],
        "segments": segments,
        "walk_forward": walk,
        "sensitivity": sensitivity,
        "comparison": comparison,
        "data_fingerprint": fingerprint,
        "engine_version": 1,
        "excluded_sessions": quality,
        "warnings": [
            "Modeled fills use fractional index-reference units. The index is not executable.",
            "Data gaps exclude entire sessions and reset indicator warm-up.",
            "Sensitivity and comparison use validation only. Revising rules after seeing "
            "holdout results can overfit.",
            "Walk-forward windows use fixed rules and chronological warm-up without fitting.",
        ],
    }
