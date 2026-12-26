from datetime import datetime, timedelta

import httpx
import pytest

from app.brokers.base import IST, MINUTES
from app.brokers.upstox import client as transport
from app.market_data.candles import CandleService
from tests.test_market_data import ms, ok, provider

START = datetime(2026, 11, 18, 9, 15, tzinfo=IST)
END = START.replace(hour=15, minute=30)
PREVIOUS = START - timedelta(days=2)


def row(stamp, price):
    return [stamp.isoformat(), price, price, price, price]


@pytest.mark.parametrize("interval", ["5m", "15m", "1h"])
def test_merge_prefers_intraday_and_excludes_partial_off_grid_and_other_day(interval):
    step = timedelta(minutes=MINUTES[interval])
    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if "/market/timings/" in path:
            start = START if path.endswith(START.date().isoformat()) else PREVIOUS
            end = start.replace(hour=15, minute=30)
            return ok([{"exchange": "NSE", "start_time": ms(start), "end_time": ms(end)}])
        if "/intraday/" in path:
            return ok({"candles": [
                row(START + step, 900), row(START, 200), row(PREVIOUS, 999),
                row(START + timedelta(minutes=1), 800),
            ]})
        return ok({"candles": [row(START, 150), row(PREVIOUS, 100)]})

    adapter = provider(handler)
    now = START + step + timedelta(minutes=3)
    snapshot = CandleService(adapter).snapshot("bank-nifty", interval, now)
    assert [item.close for item in snapshot.candles] == [100, 200]
    assert snapshot.completed_at == snapshot.expected_at == START + step
    assert snapshot.freshness == "latest_completed"
    assert any("/intraday/" in path and "Nifty Bank" in path for path in calls)


def test_keeps_history_when_intraday_errors_but_marks_missing_completion():
    def handler(request):
        path = request.url.path
        if "/market/timings/" in path:
            start = START if path.endswith(START.date().isoformat()) else PREVIOUS
            return ok([{
                "exchange": "NSE", "start_time": ms(start),
                "end_time": ms(start.replace(hour=15, minute=30)),
            }])
        if "/intraday/" in path:
            return httpx.Response(403)
        return ok({"candles": [row(PREVIOUS, 100)]})

    snapshot = CandleService(provider(handler)).snapshot(
        "nifty", "15m", START + timedelta(minutes=25)
    )
    assert snapshot.freshness == "delayed"
    assert snapshot.expected_at == START + timedelta(minutes=15)
    assert snapshot.completed_at == PREVIOUS + timedelta(minutes=15)
    assert snapshot.error == "permission_denied"


def test_hourly_short_final_slot_completes_at_session_close():
    stub = END - timedelta(minutes=15)

    def handler(request):
        if "/market/timings/" in request.url.path:
            return ok([{"exchange": "NSE", "start_time": ms(START), "end_time": ms(END)}])
        return ok({"candles": [row(stub - timedelta(hours=1), 100), row(stub, 200)]})

    service = CandleService(provider(handler))
    active = service.snapshot("nifty", "1h", END - timedelta(seconds=1))
    assert active.candles[-1].close == 100
    closed = service.snapshot("nifty", "1h", END)
    assert closed.candles[-1].close == 200
    assert closed.completed_at == END
    assert closed.freshness == "latest_completed"


def test_cache_invalidates_at_boundary_and_is_partitioned_by_trading_date(monkeypatch):
    boundary = START + timedelta(minutes=5)
    clock = [boundary - timedelta(seconds=1)]
    calls = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz)

    def handler(_):
        calls.append(clock[0])
        if len(calls) == 1:
            # The first request starts before the boundary but completes at it.
            clock[0] = boundary
        return ok({"candles": [row(START, len(calls))]})

    monkeypatch.setattr(transport, "datetime", Clock)
    adapter = provider(handler)
    key = "NSE_INDEX|Nifty 50"
    day = START.date()
    partial = adapter.candle_intraday(key, "5m", day, None)
    clock[0] = boundary
    completed = adapter.candle_intraday(key, "5m", day, boundary)
    reused = adapter.candle_intraday(key, "5m", day, boundary)
    next_day = adapter.candle_intraday(key, "5m", day + timedelta(days=1), boundary)
    assert [partial[0].close, completed[0].close, reused[0].close, next_day[0].close] == [
        1, 2, 2, 3
    ]
