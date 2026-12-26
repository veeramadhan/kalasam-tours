from datetime import datetime, time, timedelta
from decimal import Decimal
from time import perf_counter
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.base import IST, Candle
from app.brokers.upstox.client import UpstoxClient
from app.models import AgentRecord, AgentState, TelegramDelivery, User
from app.scanner.analysis import measure, rank
from app.scanner.service import BENCHMARK, Pacer, close_report, finalize, put, scan, sync
from app.scanner.universe import ScannerConfiguration, discover
from tests.conftest import PASSWORD, USERNAME

NOW = datetime(2025, 6, 2, 10, 31, tzinfo=IST)
STEP = timedelta(minutes=15)


def instrument(index):
    isin = f"INE{index:09d}"
    return {"segment": "NSE_EQ", "instrument_type": "EQ", "isin": isin,
            "instrument_key": f"NSE_EQ|{isin}", "trading_symbol": f"STOCK{index:04d}"}


def windows(day):
    return (
        [(datetime.combine(day, time(9, 15), IST), datetime.combine(day, time(15, 30), IST))]
        if day.weekday() < 5 else []
    )


def bars(day, stop=NOW, *, gain=Decimal("0.12")):
    values = []
    for opening, close in windows(day):
        for index in range(int((close - opening) / STEP)):
            stamp = opening + index * STEP
            value = Decimal(100 + day.toordinal() % 50) + gain * index
            if stamp + STEP <= stop:
                values.append(Candle(
                    open=value, high=value + 1, low=value - 1, close=value,
                    volume=30_000 + 500 * index, observed_at=stamp, received_at=NOW,
                ))
    return values


def test_discovery_uses_constituent_isin_and_excludes_suspensions():
    a, b, c = [instrument(index) for index in range(3)]
    other = {**instrument(4), "instrument_type": "BE"}
    other_series = {**a, "instrument_type": "BE"}
    fund = {**instrument(4), "isin": "INF000000004", "instrument_key": "NSE_EQ|INF000000004"}
    result = discover(
        [a, b, c, other, fund], [b, other_series],
        {a["isin"]: "Finance", b["isin"]: None, fund["isin"]: "Fund"},
    )
    assert result == [{"key": a["instrument_key"], "symbol": a["trading_symbol"],
                       "name": a["trading_symbol"], "sector": "Finance"}]


def test_indicator_and_ranking_use_complete_history_and_require_spread():
    history = [
        bar.model_copy(update={
            "open": Decimal(100 + n), "close": Decimal(100 + n),
            "high": Decimal(101 + n), "low": Decimal(99 + n),
        })
        for n, bar in enumerate(
            bar for offset in range(16, -1, -1) for bar in bars(NOW.date() - timedelta(days=offset))
        )
    ]
    assert measure(history[:199]) is None
    result = measure(history)
    assert result.indicators["ema"][9].quantize(Decimal("0.00001")) == (
        history[-1].close - 4
    )
    assert result.indicators["rsi"] == 100
    assert result.indicators["atr"].quantize(Decimal("0.001")) == 2
    cfg = ScannerConfiguration(threshold=50)
    accepted = rank(result, Decimal("0.1"), Decimal("0.2"), Decimal(3), cfg)
    assert accepted["classification"] == "bullish"
    assert accepted["score"] == sum(accepted["components"].values())
    assert 0 <= accepted["score"] <= 100
    assert accepted["signal"]["stop_loss"] < float(history[-1].close)
    assert rank(result, Decimal("0.1"), None, None, cfg)["signal"] is None


def test_stale_or_early_response_cannot_fill_a_slot():
    today = bars(NOW.date())
    grid = {row.observed_at: row.observed_at + STEP for row in today}
    early = today[-1].model_copy(update={"received_at": today[-1].observed_at})
    provider = SimpleNamespace(candle_intraday=lambda *_: [early])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Pacer, "call", lambda self, job, *args, **kwargs: job(*args, **kwargs))
        _, status, code = sync(provider, "key", today[:-1], grid, NOW, unlimited_pacer())
    assert status == "stale" and code == "missing_completed_candle"


def unlimited_pacer():
    return Pacer(8, float("inf"))


def test_upstox_backoff_reuses_supported_transport():
    statuses = iter([429, 200])
    waits = []

    def route(_):
        status = next(statuses)
        return httpx.Response(status, json={"status": "success", "data": {}})

    def wait(seconds):
        waits.append(seconds)
        client._rate_limited_until = 0

    client = UpstoxClient("synthetic", transport=httpx.MockTransport(route), wait=wait)
    try:
        assert client.api("/data")[0] == {}
        assert len(waits) == 1 and waits[0] >= 0.25
        assert client.usage()["upstox_rate_limits_since_start"] == 1
    finally:
        client.close()


@pytest.mark.parametrize("size", [50, 100, 200, 500])
def test_scanner_persistence_benchmark(migrated_db, database, monkeypatch, size):
    settings, engine, _ = migrated_db
    settings = settings.model_copy(update={"stock_scanner_max_symbols": size})
    owner = database.scalar(select(User.id))
    local = size == 50
    if local:
        put(database, owner, "stock-config", "settings", {
            "universe": "watchlist", "watchlist": ["STOCK0000"],
        })
    else:
        database.add(AgentState(user_id=owner, config={}, runtime={}, mode="running"))
    database.commit()
    listings = [instrument(index) for index in range(size)]
    monkeypatch.setattr(
        "app.scanner.service.constituents",
        lambda _: {row["isin"]: "Fixture industry" for row in listings},
    )
    monkeypatch.setattr(Pacer, "call", lambda self, job, *args, **kwargs: job(*args, **kwargs))
    counts = dict(intraday=0, historical=0, quote=0)

    def get_quote(_path, *, params):
        counts["quote"] += 1
        return {
            key: {"instrument_token": key, "timestamp": NOW.isoformat(), "depth": {
                "buy": [{"quantity": 5, "price": 100}], "sell": [{"quantity": 1, "price": 100.05}],
            }} for key in params["instrument_key"].split(",")
        }, NOW

    def past(_key, _interval, first, last, _received):
        counts["historical"] += 1
        return [bar for offset in range((last - first).days + 1)
                for bar in bars(first + timedelta(days=offset))]

    def intraday(key, *_):
        counts["intraday"] += 1
        gain = Decimal("0.10") if key == BENCHMARK else Decimal("0.24")
        return [
            bar.model_copy(update={"received_at": NOW + STEP})
            for bar in bars(NOW.date(), NOW + STEP, gain=gain)
        ]

    provider = SimpleNamespace(
        client=SimpleNamespace(master=lambda suspended=False: [] if suspended else listings,
                               api=get_quote, usage=lambda: dict(counts)),
        session_windows=lambda date, _: windows(date.astimezone(IST).date()),
        candle_history=past,
        candle_intraday=intraday,
    )
    start = perf_counter()
    first = scan(engine, provider, settings, now=NOW, telegram=True,
                 budget=120, local_nifty50=local)
    cold_seconds = perf_counter() - start
    assert first["status"] == "ok" and first["scanned"] == size
    assert counts["historical"] == size + 1
    assert counts["intraday"] == size + 1
    assert counts["quote"] == (size + 99) // 100
    replay = scan(engine, provider, settings, now=NOW, telegram=True, local_nifty50=local)
    assert replay["status"] == "already_scanned"
    summaries = select(func.count()).where(TelegramDelivery.kind == "stock_summary")
    assert database.scalar(summaries) == 1
    start = perf_counter()
    warm = scan(engine, provider, settings, now=NOW + STEP, telegram=True,
                budget=120, local_nifty50=local)
    warm_seconds = perf_counter() - start
    assert warm["scanned"] == size
    assert counts["historical"] == size + 1
    assert counts["intraday"] == 2 * (size + 1)
    assert database.scalar(select(func.count()).where(AgentRecord.kind == "stock-scan")) == 2
    if size == 50:
        market_close = windows(NOW.date())[0][1]
        with Session(engine) as db, db.begin():
            close_report(db, owner, NOW.date(), market_close, market_close, telegram=True)
        reports = select(func.count()).where(TelegramDelivery.kind == "stock_report")
        assert database.scalar(reports) == 0
        report_time = market_close + timedelta(minutes=5)
        with Session(engine) as db, db.begin():
            close_report(db, owner, NOW.date(), market_close, report_time, telegram=True)
            close_report(db, owner, NOW.date(), market_close, report_time, telegram=True)
        assert database.scalar(reports) == 1
    sizes = select(AgentRecord.kind, func.sum(func.pg_column_size(AgentRecord.payload))).where(
        AgentRecord.kind.in_(("stock-scan", "stock-bars")),
    ).group_by(AgentRecord.kind)
    payload_bytes = dict(database.execute(sizes).all())
    print(f"SCANNER size={size} cold={cold_seconds:.2f}s warm={warm_seconds:.2f}s "
          f"peak_rss={warm['rss_kib']}KiB calls={counts} bytes={payload_bytes}")


def test_scanner_configuration_requires_csrf_and_persists(api):
    client, settings = api
    assert client.get("/api/v1/scanner").status_code == 401
    origin = {"Origin": settings.frontend_origin}
    login = client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}, headers=origin,
    )
    body = {"universe": "watchlist", "watchlist": [" stock0001 ", "STOCK0001"]}
    assert client.put("/api/v1/scanner/configuration", json=body, headers=origin).status_code == 403
    headers = {**origin, "X-CSRF-Token": login.json()["csrf_token"]}
    saved = client.put("/api/v1/scanner/configuration", json=body, headers=headers)
    assert saved.status_code == 200
    result = client.get("/api/v1/scanner").json()
    assert result["configuration"]["watchlist"] == ["STOCK0001"]
    assert result["latest"] is None
    assert client.get("/api/v1/scanner/signals").json() == []


def test_expired_signal_does_not_suppress_fresh_signal_at_same_cutoff(monkeypatch):
    cutoff = NOW - timedelta(minutes=1)
    key = instrument(1)["instrument_key"]
    previous = {"direction": "bullish", "stop_loss": 90, "symbol": "STOCK0001",
                "expiry": cutoff.isoformat()}
    monkeypatch.setattr("app.scanner.service.last_scan", lambda *_: SimpleNamespace(
        payload={"active_signals": {key: previous}},
    ))
    saved = []
    monkeypatch.setattr("app.scanner.service.record",
                        lambda _, owner, kind, key, payload: saved.append((kind, payload)))
    row = {"key": key, "symbol": "STOCK0001", "score": 90,
           "signal": {"direction": "bullish", "reference_price": "100"},
           "evidence": {"bar_low": 95, "bar_high": 101}}
    scan_data = {"cutoff": cutoff.isoformat(), "stocks": [row]}
    finalize(None, "owner", scan_data, ScannerConfiguration(), NOW, NOW + 4 * STEP, False)
    assert saved[0][0] == "stock-signal"
    assert saved[0][1]["reference_price"] == "100"
    assert scan_data["active_signals"][key]["timestamp"] == cutoff.isoformat()
