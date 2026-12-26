import json
import math
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from statistics import median, pstdev

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.base import IST, MINUTES
from app.core.exceptions import ApiError
from app.models import ResearchSession
from app.research.evaluate import snapshot
from app.research.indicators import features as indicators

VERSION = 1
CLASSES = ("bearish", "neutral", "bullish")
FEATURES = (
    "return_1",
    "return_3",
    "return_5",
    "return_10",
    "ema9_20",
    "ema20_50",
    "ema50_200",
    "close_ema9",
    "close_ema200",
    "close_sma20",
    "rsi14",
    "macd",
    "macd_signal",
    "macd_histogram",
    "atr14",
    "band_position",
    "band_width",
    "volatility20",
    "momentum20",
    "body",
    "upper_wick",
    "lower_wick",
    "previous_high",
    "previous_low",
    "opening_position",
    "bar_gap",
    "session_gap",
    "minute_of_day",
    "session_progress",
    "trend_regime",
    "volatility_regime",
)


@dataclass(frozen=True)
class Point:
    at: datetime
    completed_at: datetime
    day: date
    vector: tuple[float, ...] | None
    regime: str
    volatility: float


@dataclass(frozen=True)
class Sample:
    point: Point
    target_at: datetime
    label: int


def point_sessions(days, interval, schedule):
    """Yield features for each completed candle. Boundaries reset all warm-up state."""

    def contiguous():
        group = []
        for day, bars, boundary in days:
            if boundary and group:
                yield group
                group = []
            group.append((day, bars))
        if group:
            yield group

    for block in contiguous():
        closes, returns, ranges = (deque(maxlen=n) for n in (20, 20, 20))
        for day, bars, details in indicators(block, 2):
            start, end = schedule[day]
            step = timedelta(minutes=MINUTES[interval])
            points = []
            previous_session_close = closes[-1] if closes else None
            session_gap = (
                float(bars[0].open / previous_session_close - 1) if previous_session_close else None
            )
            for bar, data in zip(bars, details, strict=True):
                close = bar.close
                previous = closes[-1] if closes else None
                if previous is not None:
                    returns.append(float(close / previous - 1))
                volatility = pstdev(returns) if len(returns) == 20 else 0.0
                atr = float(data["atr"] / close) if data["atr"] is not None else None
                ema = data["ema"]
                trend = int(ema[20] > ema[50]) if ema[50] is not None else 0
                volatile = int(atr > median(ranges)) if atr is not None and len(ranges) == 20 else 0
                if atr is not None:
                    ranges.append(atr)
                finished = min(bar.observed_at + step, end)
                direction = "uptrend" if trend else "non_uptrend"
                regime = f"{direction}:{'high_vol' if volatile else 'low_vol'}"
                vector = None
                if (
                    ema[200] is not None
                    and len(closes) == 20
                    and len(returns) == 20
                    and session_gap is not None
                    and data["opening_high"] is not None
                    and data["previous_day_high"] is not None
                ):
                    width = data["bollinger_upper"] - data["bollinger_lower"]
                    candle = bar.high - bar.low
                    initial = data["opening_high"] - data["opening_low"]
                    elapsed = (finished - start).total_seconds()
                    local = finished.astimezone(IST)
                    vector = tuple(
                        map(
                            float,
                            (
                                *(close / closes[-lag] - 1 for lag in (1, 3, 5, 10)),
                                ema[9] / ema[20] - 1,
                                ema[20] / ema[50] - 1,
                                ema[50] / ema[200] - 1,
                                close / ema[9] - 1,
                                close / ema[200] - 1,
                                close / data["sma"] - 1,
                                data["rsi"] / 100,
                                data["macd"] / close,
                                data["macd_signal"] / close,
                                data["macd_histogram"] / close,
                                atr,
                                (close - data["bollinger_lower"]) / width
                                if width
                                else Decimal(".5"),
                                width / close,
                                volatility,
                                close / closes[0] - 1,
                                (close - bar.open) / candle if candle else 0,
                                (bar.high - max(bar.open, close)) / candle if candle else 0,
                                (min(bar.open, close) - bar.low) / candle if candle else 0,
                                close / data["previous_day_high"] - 1,
                                close / data["previous_day_low"] - 1,
                                (close - data["opening_low"]) / initial
                                if initial
                                else Decimal(".5"),
                                bar.open / previous - 1,
                                session_gap,
                                local.hour * 60 + local.minute,
                                elapsed / (end - start).total_seconds(),
                                trend,
                                volatile,
                            ),
                        )
                    )
                    if not all(math.isfinite(value) for value in vector):
                        vector = None
                points.append(Point(bar.observed_at, finished, day, vector, regime, volatility))
                closes.append(close)
            yield day, bars, points


def targets(sessions, request):
    for _, bars, points in sessions:
        for i in range(len(points) - request.horizon):
            point = points[i]
            if point.vector is None:
                continue
            j = i + request.horizon
            future_return = bars[j].close / bars[i].close - 1
            boundary = Decimal(request.threshold_bps) / 10_000
            if request.volatility_adjusted:
                boundary = max(
                    boundary, Decimal(str(point.volatility * math.sqrt(request.horizon)))
                )
            label = 2 if future_return > boundary else 0 if future_return < -boundary else 1
            yield Sample(point, points[j].completed_at, label)


def input_snapshot(engine, request):
    days, excluded, candle_hash = snapshot(engine, request)
    with Session(engine) as db:
        rows = db.scalars(
            select(ResearchSession).where(
                ResearchSession.day.between(
                    request.start,
                    request.end,
                )
            )
        ).all()
    schedule = {
        row.day: tuple(datetime.fromisoformat(stamp) for stamp in row.windows[0])
        for row in rows
        if len(row.windows) == 1
    }
    return days, excluded, candle_hash, schedule


def prepare(engine, request, checkpoint):
    days, excluded, candle_hash, schedule = input_snapshot(engine, request)
    checkpoint(32)
    if len(days) < 35:
        raise ApiError(409, "insufficient_sessions", "At least 35 complete sessions are required.")
    sessions = list(point_sessions(days, request.interval, schedule))
    samples = list(targets(sessions, request))
    rows = sum(len(bars) for _, bars, _ in sessions)
    if len(samples) < 120:
        raise ApiError(409, "insufficient_samples", "Too few eligible labels after warm-up.")
    descriptor = json.dumps(
        [VERSION, FEATURES, candle_hash, request.model_dump(mode="json")],
        sort_keys=True,
        separators=(",", ":"),
    )
    coverage = {
        "source": "upstox",
        "exchange": "NSE",
        "instrument_type": "cash_index",
        "complete_sessions": len(days),
        "candles": rows,
        "eligible": len(samples),
        "features_ready": sum(
            point.vector is not None for _, _, points in sessions for point in points
        ),
        "excluded_sessions": excluded,
        "first_session": days[0][0].isoformat(),
        "last_session": days[-1][0].isoformat(),
        "feature_names": list(FEATURES),
        "class_distribution": {
            name: sum(row.label == i for row in samples) for i, name in enumerate(CLASSES)
        },
    }
    return coverage, sha256(descriptor.encode()).hexdigest(), samples, days
