from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from app.brokers.base import INDEX_KEYS, IST, ProviderError
from app.core.exceptions import ApiError


@dataclass(frozen=True)
class Depth:
    instrument_key: str
    source: str
    connected: bool
    exchange_at: datetime | None
    bid: Decimal | None
    ask: Decimal | None
    bid_size: int | None = None
    ask_size: int | None = None


class ExecutionMarket(Protocol):
    depth_supported: bool

    def contract(self, key: str, now: datetime): ...
    def session_end(self, now: datetime) -> datetime | None: ...
    def depth(self, key: str) -> Depth: ...


class UpstoxExecutionMarket:
    depth_supported = False

    def __init__(self, market):
        self.market = market

    def contract(self, key: str, now: datetime):
        if self.market.provider.source != "upstox":
            raise ApiError(409, "offline_source", "Paper execution requires verified Upstox depth.")
        try:
            catalog, ids = self.market.catalog(now)
        except ProviderError as error:
            raise ApiError(
                409, error.code, "The Upstox instrument master is unavailable."
            ) from None
        instrument = catalog.get(key)
        if (
            instrument is None
            or key not in ids
            or instrument.underlying_key not in INDEX_KEYS.values()
            or instrument.option_side not in ("CE", "PE")
            or not instrument.expiry
            or instrument.expiry < now.astimezone(IST).date()
            or not instrument.tick_size
            or not instrument.lot_size
        ):
            raise ApiError(
                409, "invalid_contract", "An unexpired NIFTY or BANK NIFTY option is required."
            )
        return instrument, ids[key]

    def session_end(self, now: datetime) -> datetime | None:
        provider = self.market.provider
        if provider.source != "upstox":
            raise ApiError(409, "offline_source", "Paper execution requires verified Upstox depth.")
        try:
            return next(
                (end for start, end in provider.session_windows(now, "NFO") if start <= now < end),
                None,
            )
        except ProviderError as error:
            raise ApiError(
                409, error.code, "The NSE derivatives session could not be verified."
            ) from None

    def depth(self, key: str) -> Depth:
        # REST response time, feed tick time and last trade time do not attest
        # the exchange observation time of this instrument's executable depth.
        raise ApiError(
            409,
            "unverified_depth",
            "Upstox does not provide a verified exchange timestamp for executable option depth.",
        )
