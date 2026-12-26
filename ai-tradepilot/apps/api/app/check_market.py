"""Probe documented read-only REST and WebSocket permissions from the backend."""

import sys
from datetime import UTC, datetime

from websockets.exceptions import WebSocketException

from app.brokers.base import INDEX_KEYS, IST, ProviderError
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.feed import connect_feed, subscribe
from app.brokers.upstox.provider import UpstoxProvider
from app.config import Settings
from app.market_data.candles import CandleService


def check_completed_candles(provider) -> int:
    service = CandleService(provider)
    failures = 0
    for index in INDEX_KEYS:
        for interval in ("5m", "15m", "1h"):
            now = datetime.now(UTC)
            try:
                session_open = provider.session(now)
                snapshot = service.snapshot(index, interval, now)
            except ProviderError as error:
                print(f"{index} {interval} at {now.astimezone(IST).isoformat()} {error.code}")
                failures += 1
                continue

            def stamp(value):
                return value.astimezone(IST).isoformat() if value is not None else "unavailable"

            latest = snapshot.candles[-1].observed_at if snapshot.candles else None
            print(
                f"{index} {interval} checked={stamp(now)} open={session_open} "
                f"latest_start={stamp(latest)} completed={stamp(snapshot.completed_at)} "
                f"expected={stamp(snapshot.expected_at)} freshness={snapshot.freshness} "
                f"error={snapshot.error or 'none'}"
            )
            failures += not (
                session_open and snapshot.freshness == "latest_completed"
                and snapshot.completed_at.astimezone(IST).date() == now.astimezone(IST).date()
            )
    return int(failures != 0)


def main() -> int:
    settings = Settings()
    token = settings.upstox_analytics_token
    if settings.market_provider != "upstox" or not token or not token.get_secret_value():
        print("Select the Upstox provider and configure its Analytics Token in the backend.")
        return 1

    provider = UpstoxProvider(UpstoxClient(token.get_secret_value()))
    if "--completed-candles" in sys.argv[1:]:
        try:
            return check_completed_candles(provider)
        finally:
            provider.close()
    now = datetime.now(UTC)
    key = INDEX_KEYS["nifty"]
    expiry = None

    def instruments():
        nonlocal expiry
        current = [
            item.expiry
            for item in provider.instruments()
            if item.underlying_key == key
            and item.expiry
            and item.expiry >= now.astimezone(IST).date()
        ]
        if not current:
            raise ProviderError("expiry_unavailable")
        expiry = min(current)

    def options():
        if expiry is None:
            raise ProviderError("expiry_unavailable")
        if not provider.options(key, expiry).rows:
            raise ProviderError("missing_data")

    def websocket():
        with connect_feed(provider.authorize_stream()) as socket:
            subscribe(socket)
            frame = socket.recv(timeout=6)
            if not isinstance(frame, bytes) or not frame:
                raise ProviderError("malformed_response")

    failures = 0
    try:
        for name, probe in (
            ("NSE instrument master", instruments),
            ("Index quote", lambda: provider.quote(key)),
            ("Historical candles", lambda: provider.candles(key, "15m", now)),
            ("NSE market timings", lambda: provider.session(now)),
            ("Option chain", options),
            ("Market Data Feed V3", websocket),
        ):
            try:
                values = probe()
                if isinstance(values, list) and not values:
                    raise ProviderError("missing_data")
                print(f"{name}: OK")
            except ProviderError as error:
                failures += 1
                print(f"{name}: {error.code}")
            except (OSError, ValueError, WebSocketException):
                failures += 1
                print(f"{name}: disconnected")
    finally:
        provider.close()
    return int(failures != 0)


if __name__ == "__main__":
    sys.exit(main())
