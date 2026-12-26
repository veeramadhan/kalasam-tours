from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from app.brokers.base import INDEX_KEYS, IST, MINUTES, Candle, Index, Interval, ProviderError


def candle_slots(windows, step):
    slots = {}
    for start, end in sorted(windows):
        while start < end:
            slots[start] = min(start + step, end)
            start += step
    return slots


def completed_slots(windows, step, day, now):
    return {
        stamp: end
        for stamp, end in candle_slots(windows, step).items()
        if stamp.astimezone(IST).date() == day and end <= now
    }


@dataclass
class CandleSnapshot:
    candles: list[Candle] = field(default_factory=list)
    completed_at: datetime | None = None
    expected_at: datetime | None = None
    freshness: str = "unavailable"
    error: str | None = None


class CandleService:
    def __init__(self, provider):
        self.provider = provider

    def snapshot(self, index: Index, interval: Interval, now: datetime) -> CandleSnapshot:
        provider = self.provider
        key = INDEX_KEYS[index]
        if provider.source == "offline":
            return CandleSnapshot(provider.candles(key, interval, now), freshness="demo")

        day = now.astimezone(IST).date()
        step = timedelta(minutes=MINUTES[interval])
        start = day - timedelta(days=7)
        slots = {}
        today = {}
        calendar_error = None
        expected_at = None
        # Walk backwards until the latest expected boundary is known. Load older
        # session grids below only for dates represented in the broker response.
        calendars = {}
        for offset in range(8):
            date = day - timedelta(days=offset)
            try:
                windows = provider.session_windows(datetime.combine(date, time.min, IST), "NSE")
            except ProviderError as error:
                calendar_error = error.code
                break
            daily = calendars[date] = completed_slots(windows, step, date, now)
            if not offset:
                today = daily
            if daily:
                expected_at = max(daily.values())
                break

        errors = []
        merged = {}
        # Intraday takes precedence for today's overlapping timestamps.
        sources = ["historical", "intraday"] if today else ["historical"]
        for source in sources:
            try:
                if source == "historical":
                    bars = provider.candle_history(key, interval, start, day, expected_at)
                else:
                    bars = provider.candle_intraday(key, interval, day, expected_at)
            except ProviderError as error:
                errors.append(error.code)
                continue

            for bar in bars:
                date = bar.observed_at.astimezone(IST).date()
                if not start <= date <= day or (source == "intraday" and date != day):
                    continue
                if date not in calendars:
                    try:
                        windows = provider.session_windows(bar.observed_at, "NSE")
                        calendars[date] = completed_slots(windows, step, date, now)
                    except ProviderError as error:
                        calendars[date] = {}
                        errors.append(error.code)
                end = calendars[date].get(bar.observed_at)
                # A cached in-progress response cannot become a completed bar
                # just because the wall clock has crossed the boundary.
                if end is not None and end <= bar.received_at:
                    merged[bar.observed_at] = bar
                    slots[bar.observed_at] = end

        candles = [merged[stamp] for stamp in sorted(merged)[-200:]]
        completed_at = slots[candles[-1].observed_at] if candles else None
        freshness = "unavailable"
        error = calendar_error
        if candles and expected_at is not None and not calendar_error:
            freshness = "latest_completed" if completed_at == expected_at else "delayed"
            if freshness == "delayed" and errors:
                error = errors[0]
        if not candles:
            error = error or next(iter(errors), "missing_data")
        return CandleSnapshot(candles, completed_at, expected_at, freshness, error)
