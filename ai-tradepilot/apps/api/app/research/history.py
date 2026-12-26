from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from time import sleep

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.brokers.base import INDEX_KEYS, IST, MINUTES, Candle, ProviderError
from app.market_data.candles import candle_slots
from app.models import HistoricalBar, HistoryCoverage, ResearchSession

PRICE_SCALE = Decimal(".000001")


def dates(start, end):
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def bounds(start, end):
    return (
        datetime.combine(start, time.min, IST),
        datetime.combine(end + timedelta(days=1), time.min, IST),
    )


def bar_query(window):
    start, end = bounds(window.start, window.end)
    return (
        select(HistoricalBar)
        .where(
            HistoricalBar.symbol == window.index,
            HistoricalBar.interval == window.interval,
            HistoricalBar.observed_at >= start,
            HistoricalBar.observed_at < end,
        )
        .order_by(HistoricalBar.observed_at)
    )


def grid(windows, interval):
    step = timedelta(minutes=MINUTES[interval])
    if len(windows) != 1:
        return {}
    start, end = (datetime.fromisoformat(value).astimezone(UTC) for value in windows[0])
    return candle_slots([(start, end)], step)


def normalize(raw, received):
    bars = defaultdict(dict)
    duplicates = defaultdict(int)
    invalid = defaultdict(int)
    unassigned = 0
    for row in raw:
        day = None
        try:
            if not isinstance(row, list) or not isinstance(row[0], str):
                raise ValueError
            candle = Candle(
                observed_at=row[0],
                received_at=received,
                open=row[1],
                high=row[2],
                low=row[3],
                close=row[4],
                volume=row[5] if len(row) > 5 else None,
            )
            stamp = candle.observed_at.astimezone(UTC)
            day = stamp.astimezone(IST).date()
            values = tuple(
                getattr(candle, field).quantize(PRICE_SCALE)
                for field in ("open", "high", "low", "close")
            ) + (candle.volume,)
            if min(values[:4]) <= 0 or max(values[:4]) >= 10**12:
                raise ValueError
            if candle.volume is not None and candle.volume >= 2**63:
                raise ValueError
            previous = bars[day].get(stamp)
            if previous is not None:
                duplicates[day] += 1
                if previous != values:
                    invalid[day] += 1
            else:
                bars[day][stamp] = values
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
            if day is None:
                try:
                    parsed = datetime.fromisoformat(row[0])
                    if parsed.utcoffset() is None:
                        raise ValueError
                    day = parsed.astimezone(IST).date()
                except (ValueError, TypeError, IndexError, KeyError, OverflowError):
                    unassigned += 1
                    continue
            invalid[day] += 1
    return bars, duplicates, invalid, unassigned


def persist_day(db, window, day, windows, incoming, duplicates, invalid):
    expectations = grid(windows, window.interval)
    start, end = bounds(day, day)
    previous = db.scalars(
        select(HistoricalBar).where(
            HistoricalBar.symbol == window.index,
            HistoricalBar.interval == window.interval,
            HistoricalBar.observed_at >= start,
            HistoricalBar.observed_at < end,
        )
    ).all()
    values = {
        row.observed_at: (row.open, row.high, row.low, row.close, row.volume) for row in previous
    }
    conflicts = 0
    rows = []
    for stamp, prices in incoming.items():
        if stamp not in expectations:
            invalid += 1
            continue
        if stamp in values:
            conflicts += int(values[stamp] != prices)
            continue
        values[stamp] = prices
        opening, high, low, close, volume = prices
        rows.append(
            dict(
                symbol=window.index,
                interval=window.interval,
                observed_at=stamp,
                open=opening,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )
    if rows:
        db.execute(insert(HistoricalBar).values(rows).on_conflict_do_nothing())
    stored = len(expectations.keys() & values.keys())
    missing = len(expectations) - stored
    status = (
        "unsupported_session"
        if len(windows) > 1
        else "warning"
        if invalid or conflicts
        else "closed"
        if not windows
        else "incomplete"
        if missing
        else "complete"
    )
    existing = db.get(HistoryCoverage, (window.index, window.interval, day))
    if existing and existing.conflicts:
        conflicts = max(conflicts, existing.conflicts)
        status = "warning"
    if existing is None:
        existing = HistoryCoverage(symbol=window.index, interval=window.interval, day=day)
        db.add(existing)
    existing.expected, existing.stored, existing.missing = len(expectations), stored, missing
    existing.duplicates, existing.invalid, existing.conflicts = duplicates, invalid, conflicts
    existing.status = status


def coverage(db, window):
    rows = db.scalars(
        select(HistoryCoverage)
        .where(
            HistoryCoverage.symbol == window.index,
            HistoryCoverage.interval == window.interval,
            HistoryCoverage.day.between(window.start, window.end),
        )
        .order_by(HistoryCoverage.day)
    ).all()
    return {row.day: row for row in rows}


def download(engine, provider, window, checkpoint, wait=sleep):
    if provider.source != "upstox":
        raise ProviderError("real_history_unavailable")

    def request(fetch):
        for attempt in range(4):
            checkpoint()
            try:
                return fetch()
            except ProviderError as error:
                if (
                    error.code not in ("rate_limited", "disconnected", "upstream_unavailable")
                    or attempt == 3
                ):
                    raise
                for _ in range((2, 5, 15)[attempt]):
                    checkpoint()
                    wait(1)

    with Session(engine) as db:
        known = coverage(db, window)
        pending = [
            day
            for day in dates(window.start, window.end)
            if day not in known or known[day].status not in ("complete", "closed")
        ]
        total = (window.end - window.start).days + 1
    done = total - len(pending)
    for offset in range(0, len(pending), 14):
        batch = pending[offset : offset + 14]
        # Split sparse unfinished dates into provider-safe windows.
        while batch:
            chunk = [day for day in batch if (day - batch[0]).days < 14]
            batch = batch[len(chunk) :]
            raw, received = request(
                lambda: provider.historical_window(
                    INDEX_KEYS[window.index],
                    window.interval,
                    chunk[0],
                    chunk[-1],
                )
            )
            bars, duplicates, invalid, unassigned = normalize(raw, received)
            if unassigned or any(
                not chunk[0] <= day <= chunk[-1] for day in bars.keys() | invalid.keys()
            ):
                raise ProviderError("unmappable_historical_data")
            for day in chunk:
                checkpoint()
                with Session(engine) as db:
                    cached = db.get(ResearchSession, day)
                    windows = cached.windows if cached else None
                if windows is None:
                    midnight = datetime.combine(day, time.min, IST)
                    times = request(lambda: provider.session_windows(midnight, "NSE"))
                    windows = [[start.isoformat(), end.isoformat()] for start, end in times]
                    wait(0.15)
                with Session(engine) as db, db.begin():
                    db.execute(
                        insert(ResearchSession)
                        .values(day=day, windows=windows)
                        .on_conflict_do_nothing()
                    )
                    persist_day(db, window, day, windows, bars[day], duplicates[day], invalid[day])
                done += 1
                checkpoint(int(done * 99 / total))
    checkpoint(99)
