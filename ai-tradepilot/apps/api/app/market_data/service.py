from datetime import UTC, date, datetime, timedelta
from threading import Lock
from uuid import UUID

from app.brokers.base import (
    INDEX_KEYS,
    IST,
    Index,
    InstrumentMetadata,
    Interval,
    MarketDataProvider,
    ProviderError,
    Quote,
)
from app.market_data.candles import CandleService
from app.market_data.storage import MarketStorage, observation
from app.schemas.market import MarketInstruments, MarketOptions, MarketOverview, SessionState


def quote_quality(quote: Quote, now: datetime, max_age: int) -> str:
    if quote.observed_at is None:
        return "missing_timestamp"
    age = (now - quote.observed_at).total_seconds()
    if age < -5:
        return "future_timestamp"
    return "stale" if age > max_age else "fresh"


class MarketService:
    def __init__(
        self,
        provider: MarketDataProvider,
        storage: MarketStorage,
        max_age: int,
        *,
        cloud: bool = False,
    ):
        self.provider = provider
        self.candle_data = CandleService(provider)
        self.storage = storage
        self.max_age = max_age
        self.cloud = cloud
        self.stream_status = "disabled"
        self._catalog: dict[str, InstrumentMetadata] = {}
        self._ids: dict[str, UUID] = {}
        self._catalog_expires = datetime.min.replace(tzinfo=UTC)
        self._catalog_error: str | None = None
        self._catalog_lock = Lock()

    def catalog(self, now: datetime) -> tuple[dict[str, InstrumentMetadata], dict[str, UUID]]:
        with self._catalog_lock:
            if now >= self._catalog_expires:
                try:
                    records = self.provider.instruments()
                    ids = (
                        self.storage.sync(records, now)
                        if self.provider.source == "upstox" and not self.cloud
                        else {}
                    )
                    self._catalog = {item.provider_key: item for item in records}
                    self._ids = ids
                    self._catalog_expires = now + timedelta(minutes=30)
                    self._catalog_error = None
                except ProviderError as error:
                    self._catalog_error = error.code
                    self._catalog_expires = now + timedelta(seconds=20)
            if self._catalog_error:
                raise ProviderError(self._catalog_error)
            return self._catalog, self._ids

    def session(self, now: datetime, exchange: str = "NSE") -> SessionState:
        if self.provider.source == "offline":
            return "demo"
        try:
            return "open" if self.provider.session(now, exchange) else "closed"
        except ProviderError:
            return "unknown"

    def instruments(self, index: Index, now: datetime) -> MarketInstruments:
        source = self.provider.source
        key = INDEX_KEYS[index]
        try:
            catalog, _ = self.catalog(now)
            instruments = [
                item
                for item in catalog.values()
                if item.provider_key == key
                or (
                    item.underlying_key == key
                    and item.expiry is not None
                    and (source == "offline" or item.expiry >= now.astimezone(IST).date())
                )
            ]
            expiries = sorted({item.expiry for item in instruments if item.expiry})
            return MarketInstruments(source=source, instruments=instruments, expiries=expiries)
        except ProviderError as error:
            return MarketInstruments(source=source, instruments=[], expiries=[], error=error.code)

    def overview(self, index: Index, interval: Interval, now: datetime) -> MarketOverview:
        key = INDEX_KEYS[index]
        response = MarketOverview(
            source=self.provider.source, session=self.session(now), stream=self.stream_status
        )
        try:
            _, ids = self.catalog(now)
        except ProviderError:
            ids = {}
        instrument_id = ids.get(key)
        try:
            stream_quote = (
                self.storage.last_stream_quote(key, instrument_id)
                if (not self.cloud and instrument_id and self.stream_status == "connected")
                else None
            )
            using_stream = (
                stream_quote is not None
                and quote_quality(stream_quote, now, self.max_age) == "fresh"
            )
            quote = stream_quote if using_stream else self.provider.quote(key)
            quality = (
                "demo"
                if self.provider.source == "offline"
                else quote_quality(quote, now, self.max_age)
            )
            response.quote = quote
            response.quote_quality = quality
            if not self.cloud and instrument_id and not using_stream:
                self.persist_quote(quote, instrument_id, "quote_rest", quality)
        except ProviderError as error:
            response.quote_error = error.code
        try:
            snapshot = self.candle_data.snapshot(index, interval, now)
            candles = response.candles = snapshot.candles
            response.candle_error = snapshot.error
            response.candle_freshness = snapshot.freshness
            response.candle_completed_at = snapshot.completed_at
            response.candle_expected_at = snapshot.expected_at
            if instrument_id and not self.cloud:
                self.storage.persist(
                    [
                        observation(
                            instrument_id,
                            f"candle_{interval}",
                            item.observed_at,
                            item.received_at,
                            "demo" if self.provider.source == "offline" else "completed",
                            item.model_dump(mode="json", exclude={"received_at"}),
                            item.observed_at.astimezone(UTC).isoformat(),
                        )
                        for item in candles
                    ],
                    revise=True,
                )
        except ProviderError as error:
            response.candle_error = error.code
        return response

    def persist_quote(self, quote: Quote, instrument_id: UUID, kind: str, quality: str):
        if self.cloud:
            return
        stamp = quote.observed_at or quote.received_at.replace(second=0, microsecond=0)
        self.storage.persist(
            [
                observation(
                    instrument_id,
                    kind,
                    quote.observed_at,
                    quote.received_at,
                    quality,
                    {"price": str(quote.price)},
                    f"{stamp.isoformat()}|{quote.price.normalize()}",
                )
            ]
        )

    def accept_stream_quotes(self, quotes: list[Quote]):
        if self.cloud:
            return
        catalog, ids = self.catalog(datetime.now(UTC))
        for quote in quotes:
            key = quote.instrument_key
            if key in catalog and key in ids:
                quality = quote_quality(quote, quote.received_at, self.max_age)
                if quality not in ("future_timestamp", "missing_timestamp"):
                    self.persist_quote(quote, ids[key], "quote_stream", quality)

    def options(self, index: Index, expiry: date, now: datetime) -> MarketOptions:
        key = INDEX_KEYS[index]
        response = MarketOptions(source=self.provider.source, session=self.session(now, "NFO"))
        try:
            catalog, ids = self.catalog(now)
            contracts = {
                k: item
                for k, item in catalog.items()
                if item.underlying_key == key and item.expiry == expiry
            }
            if not contracts or (
                self.provider.source == "upstox" and expiry < now.astimezone(IST).date()
            ):
                raise ProviderError("expiry_unavailable")
            snapshot = self.provider.options(key, expiry)
            stored = []
            for row in snapshot.rows:
                for attribute, side in (("call", "CE"), ("put", "PE")):
                    leg = getattr(row, attribute)
                    if leg is None:
                        continue
                    contract = contracts.get(leg.instrument_key)
                    if (
                        not contract
                        or contract.option_side != side
                        or contract.strike != row.strike
                    ):
                        raise ProviderError("instrument_mismatch")
                    leg.lot_size = contract.lot_size
                    if leg.instrument_key in ids:
                        stamp = snapshot.received_at.isoformat()
                        stored.append(
                            observation(
                                ids[leg.instrument_key],
                                "option_snapshot",
                                None,
                                snapshot.received_at,
                                "missing_timestamp",
                                leg.model_dump(mode="json"),
                                stamp,
                            )
                        )
            if not self.cloud:
                self.storage.persist(stored)
            response.rows = snapshot.rows
            response.received_at = snapshot.received_at
            response.quality = "demo" if self.provider.source == "offline" else "missing_timestamp"
            if not response.rows:
                response.error = "missing_data"
        except ProviderError as error:
            response.error = error.code
        return response
