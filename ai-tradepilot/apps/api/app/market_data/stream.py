from datetime import UTC, datetime
from random import uniform
from threading import Event, Thread

from sqlalchemy.exc import SQLAlchemyError
from websockets.exceptions import WebSocketException

from app.brokers.base import ProviderError
from app.brokers.upstox.feed import connect_feed, read_quotes, subscribe
from app.brokers.upstox.provider import UpstoxProvider
from app.market_data.service import MarketService


class MarketStream:
    def __init__(self, provider: UpstoxProvider, service: MarketService, connect=connect_feed):
        self.provider = provider
        self.service = service
        self.connect = connect
        self.stop = Event()
        self.thread = Thread(target=self.run, name="tradepilot-upstox-feed", daemon=True)
        self.latest = {}

    def run(self):
        attempts = 0
        while not self.stop.is_set():
            try:
                if not self.provider.session(datetime.now(UTC)):
                    self.service.stream_status = "idle"
                    self.stop.wait(45)
                    continue
                self.service.stream_status = "connecting"
                # Authorize again on every reconnect because the URI is single-use.
                with self.connect(self.provider.authorize_stream()) as socket:
                    subscribe(socket)
                    self.service.stream_status = "connected"
                    while not self.stop.is_set():
                        if not self.provider.session(datetime.now(UTC)):
                            break
                        try:
                            frame = socket.recv(timeout=5)
                        except TimeoutError:
                            # A quiet feed can continue to receive WebSocket ping frames.
                            continue
                        attempts = 0
                        quotes = read_quotes(frame)
                        pending = []
                        for quote in quotes:
                            previous = self.latest.get(quote.instrument_key)
                            tick = (quote.observed_at, quote.price)
                            if previous is None or (tick != previous and tick[0] >= previous[0]):
                                pending.append(quote)
                        if pending:
                            self.service.accept_stream_quotes(pending)
                            for quote in pending:
                                self.latest[quote.instrument_key] = (quote.observed_at, quote.price)
                if not self.stop.is_set():
                    self.service.stream_status = "idle"
            except (ProviderError, OSError, ValueError, WebSocketException, SQLAlchemyError):
                self.service.stream_status = "disconnected"
                self.stop.wait(min(60, 2 ** min(attempts, 6)) + uniform(0, 0.25))
                attempts += 1
