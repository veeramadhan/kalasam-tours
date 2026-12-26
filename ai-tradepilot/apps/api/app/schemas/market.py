from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.brokers.base import Candle, InstrumentMetadata, OptionRow, Quote, Source

SessionState = Literal["open", "closed", "unknown", "demo"]


class MarketOverview(BaseModel):
    source: Source
    session: SessionState
    stream: Literal["disabled", "idle", "connecting", "connected", "disconnected"]
    quote: Quote | None = None
    quote_quality: str = "unavailable"
    quote_error: str | None = None
    candles: list[Candle] = []
    candle_freshness: str = "unavailable"
    candle_completed_at: datetime | None = None
    candle_expected_at: datetime | None = None
    candle_error: str | None = None


class MarketInstruments(BaseModel):
    source: Source
    instruments: list[InstrumentMetadata]
    expiries: list[date]
    error: str | None = None


class MarketOptions(BaseModel):
    source: Source
    session: SessionState
    rows: list[OptionRow] = []
    received_at: datetime | None = None
    quality: str = "unavailable"
    error: str | None = None
