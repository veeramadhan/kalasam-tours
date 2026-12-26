import gzip
import json
from datetime import date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.base import INDEX_KEYS, IST, ProviderError, Quote
from app.brokers.upstox import client as transport_module
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.feed import FeedResponse, decode_quotes
from app.brokers.upstox.provider import UpstoxProvider
from app.market_data.service import MarketService, quote_quality
from app.market_data.storage import MarketStorage
from app.market_data.stream import MarketStream
from app.models import Instrument, MarketObservation
from tests.conftest import PASSWORD, USERNAME

KEY = INDEX_KEYS["nifty"]
NOW = datetime(2026, 11, 23, 10, 15, tzinfo=IST)
EXPIRY = date(2026, 11, 24)
TOKEN = "synthetic-provider-test-only"


def ms(value):
    return int(value.timestamp() * 1000)


def ok(data):
    return httpx.Response(200, json={"status": "success", "data": data})


def provider(handler, *, wait=lambda _: None):
    return UpstoxProvider(UpstoxClient(TOKEN, httpx.MockTransport(handler), wait=wait))


def master():
    indexes = [
        dict(instrument_key=key, trading_symbol=key.split("|")[1]) for key in INDEX_KEYS.values()
    ]
    return indexes + [
        dict(
            instrument_key=f"NSE_FO|{side}",
            trading_symbol=f"NIFTY TEST {side}",
            segment="NSE_FO",
            instrument_type=side,
            underlying_key=KEY,
            lot_size=65,
            strike_price=24000,
            tick_size=5,
            expiry=ms(datetime(2026, 11, 24, 23, 59, tzinfo=IST)),
        )
        for side in ("CE", "PE")
    ]


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "authentication_failed"),
        (403, "permission_denied"),
    ],
)
def test_rejected_or_expired_token(status, code):
    def handler(request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(status, json={"error": f"Token expired or refused: {TOKEN}"})

    adapter = provider(handler)
    with pytest.raises(ProviderError, match=code) as error:
        adapter.quote(KEY)
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ([], "malformed_response"),
        ({}, "missing_data"),
        ({"NSE_INDEX:Nifty 50": {"last_price": "not a price"}}, "malformed_response"),
    ],
)
def test_quote_response_validation(payload, error):
    adapter = provider(lambda _: ok(payload))
    with pytest.raises(ProviderError, match=error):
        adapter.quote(KEY)


def test_master_separates_credentials_and_preserves_contract_metadata():
    def handler(request):
        assert request.url.host == "assets.upstox.com"
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=gzip.compress(json.dumps(master()).encode()))

    records = provider(handler).instruments()
    option = next(item for item in records if item.option_side == "CE")
    assert option.tick_size == Decimal("0.05")
    assert (option.expiry, option.strike, option.lot_size, option.underlying_key) == (
        EXPIRY,
        Decimal(24000),
        65,
        KEY,
    )


def test_rate_limit_recovery_and_cooldown(monkeypatch):
    clock = [1.0]
    calls = []
    monkeypatch.setattr(transport_module, "monotonic", lambda: clock[0])

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if len(calls) == 2:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return ok({"NSE_INDEX:Nifty 50": {"last_price": 24000, "last_trade_time": ms(NOW)}})

    def wait(delay):
        clock[0] += delay

    adapter = provider(handler, wait=wait)
    with pytest.raises(ProviderError, match="rate_limited"):
        adapter.quote(KEY)
    with pytest.raises(ProviderError, match="rate_limited"):
        adapter.quote(KEY)
    assert len(calls) == 2
    clock[0] += 3
    assert adapter.quote(KEY).price == 24000


def test_transport_retries_and_does_not_follow_redirects():
    calls = []
    waits = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectError("upstream failed")
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(302, headers={"Location": "https://example.test/"})

    with pytest.raises(ProviderError, match="upstream_unavailable"):
        provider(handler, wait=waits.append).quote(KEY)
    assert len(calls) == 3 and waits == [0.25, 0.5]
    assert all(call.url.host == "api.upstox.com" for call in calls)


def test_quote_quality_uses_exchange_time():
    quote = Quote(instrument_key=KEY, price=24000, received_at=NOW, observed_at=NOW)
    assert quote_quality(quote, NOW, 120) == "fresh"
    assert quote_quality(quote, NOW + timedelta(minutes=3), 120) == "stale"
    assert quote_quality(quote, NOW - timedelta(minutes=1), 120) == "future_timestamp"
    assert (
        quote_quality(quote.model_copy(update={"observed_at": None}), NOW, 120)
        == "missing_timestamp"
    )


def test_market_timings_and_historical_normalization():
    session_end = NOW.replace(hour=15, minute=30)
    older = NOW - timedelta(minutes=20)

    def handler(request):
        if request.url.path.startswith("/v2/market/timings/"):
            assert request.url.path.endswith("/2026-11-23")
            return ok(
                [
                    {
                        "exchange": "NSE",
                        "start_time": ms(NOW.replace(hour=9)),
                        "end_time": ms(session_end),
                    }
                ]
            )
        assert "/minutes/15/2026-11-23/2026-11-16" in request.url.path
        rows = [[ts.isoformat(), 100, 110, 95, 102, None] for ts in [NOW, older, older]]
        return ok({"candles": rows})

    adapter = provider(handler)
    assert adapter.session(NOW)
    assert not adapter.session(session_end)
    rows = adapter.candles(KEY, "15m", NOW)
    assert len(rows) == 1 and rows[0].observed_at == older and rows[0].volume is None


def frame(timestamp, price):
    response = FeedResponse()
    entry = response.feeds[KEY].ltpc
    entry.ltt = ms(timestamp)
    entry.ltp = price
    return response.SerializeToString()


def test_stream_reauthorizes_on_disconnect_and_discards_duplicates(monkeypatch):
    class Adapter:
        connections = 0

        def session(self, _):
            return True

        def authorize_stream(self):
            self.connections += 1
            return f"wss://feed.upstox.com/?single-use={self.connections}"

    class Sink:
        stream_status = "disabled"
        ticks = []

        def accept_stream_quotes(self, quotes):
            self.ticks.extend(quotes)
            if len(self.ticks) == 2:
                stream.stop.set()

    class Socket:
        def __init__(self, frames):
            self.frames = iter(frames)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def send(self, message):
            assert isinstance(message, bytes) and json.loads(message)["data"]["mode"] == "ltpc"

        def recv(self, timeout):
            try:
                return next(self.frames)
            except StopIteration:
                raise OSError("closed") from None

    urls = []
    tick = frame(NOW, 24000)
    assert decode_quotes(b"\xff", NOW) == []

    def connect(uri):
        urls.append(uri)
        return Socket(
            [tick]
            if len(urls) == 1
            else [
                tick,
                frame(NOW - timedelta(seconds=1), 24001),
                frame(NOW + timedelta(seconds=1), 24002),
            ]
        )

    sink = Sink()
    stream = MarketStream(Adapter(), sink, connect)
    monkeypatch.setattr(stream.stop, "wait", lambda _: None)
    stream.run()
    assert len(set(urls)) == 2
    assert [item.price for item in sink.ticks] == [24000, 24002]


def test_context_rejects_untrusted_websocket_redirects():
    adapter = provider(lambda _: ok({"authorized_redirect_uri": "wss://evil.test/?code=secret"}))
    with pytest.raises(ProviderError, match="malformed_response"):
        adapter.authorize_stream()


def test_persistence_and_missing_option_timestamp(migrated_db):
    _, engine, _ = migrated_db

    def handler(request):
        if request.url.host == "assets.upstox.com":
            return httpx.Response(200, json=master())
        path = request.url.path
        if path.startswith("/v2/market/timings/"):
            previous = NOW - timedelta(days=1)
            return ok([{
                "exchange": "NSE",
                "start_time": ms(previous.replace(hour=9, minute=15)),
                "end_time": ms(previous.replace(hour=15, minute=30)),
            }] if path.endswith(previous.date().isoformat()) else [])
        if path == "/v3/market-quote/quotes":
            return ok({"NSE_INDEX:Nifty 50": {"last_price": 24000, "last_trade_time": ms(NOW)}})
        if path.startswith("/v3/historical-candle/"):
            stamp = (NOW - timedelta(days=1, hours=1)).isoformat()
            return ok({"candles": [[stamp, 100, 110, 95, 101]]})
        assert path == "/v2/option/chain"
        return ok(
            [
                {
                    "underlying_key": KEY,
                    "expiry": EXPIRY.isoformat(),
                    "strike_price": 24000,
                    "call_options": {
                        "instrument_key": "NSE_FO|CE",
                        "market_data": {"bid_price": 4},
                    },
                }
            ]
        )

    service = MarketService(provider(handler), MarketStorage(engine), 120)
    assert service.overview("nifty", "15m", NOW).session == "closed"
    assert service.overview("nifty", "15m", NOW).quote_quality == "fresh"
    result = service.options("nifty", EXPIRY, NOW)
    assert result.quality == "missing_timestamp"
    assert result.rows[0].call.lot_size == 65
    assert result.rows[0].call.delta is None
    service.options("nifty", EXPIRY, NOW)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Instrument)) == 4
        assert db.scalar(select(func.count()).select_from(MarketObservation)) == 3
        row = db.scalar(
            select(MarketObservation).where(MarketObservation.kind == "option_snapshot")
        )
        assert row.source == "upstox" and row.observed_at is None and row.received_at


def test_offline_api_is_explicit_and_protected(api):
    client, settings = api
    path = "/api/v1/market/overview?index=nifty"
    assert client.get(path).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": USERNAME, "password": PASSWORD},
            headers={"Origin": settings.frontend_origin},
        ).status_code
        == 200
    )
    body = client.get(path).json()
    assert body["source"] == "offline" and body["session"] == "demo"
    assert body["quote_quality"] == "demo" and body["candles"]
    instruments = client.get("/api/v1/market/instruments?index=bank-nifty").json()
    expiry = instruments["expiries"][0]
    option = client.get(f"/api/v1/market/options?index=bank-nifty&expiry={expiry}").json()
    assert option["source"] == "offline" and option["quality"] == "demo"
    assert option["rows"][0]["call"]["delta"] is None
    assert client.get("/api/v1/market/overview?index=invalid").status_code == 422
