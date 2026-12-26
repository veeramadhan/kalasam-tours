from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field, model_validator

IST = ZoneInfo("Asia/Kolkata")
Index = Literal["nifty", "bank-nifty"]
Interval = Literal["5m", "15m", "1h"]
Source = Literal["upstox", "offline"]
INDEX_KEYS: dict[Index, str] = {"nifty": "NSE_INDEX|Nifty 50", "bank-nifty": "NSE_INDEX|Nifty Bank"}
MINUTES = {"5m": 5, "15m": 15, "1h": 60}


AUTH_ERRORS = {"authentication_failed", "permission_denied", "token_missing"}


class ProviderError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class InstrumentMetadata(BaseModel):
    provider_key: str = Field(min_length=1, max_length=96)
    symbol: str = Field(min_length=1, max_length=96)
    underlying_key: str | None = None
    expiry: date | None = None
    strike: Decimal | None = Field(default=None, gt=0)
    option_side: Literal["CE", "PE"] | None = None
    lot_size: int | None = Field(default=None, gt=0)
    tick_size: Decimal | None = Field(default=None, gt=0)


class Quote(BaseModel):
    instrument_key: str
    price: Decimal = Field(gt=0)
    observed_at: AwareDatetime | None = None
    received_at: AwareDatetime
    depth: dict | None = Field(default=None, exclude=True)
    depth_observed_at: AwareDatetime | None = Field(default=None, exclude=True)


class Candle(BaseModel):
    observed_at: AwareDatetime
    received_at: AwareDatetime
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_range(self):
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("Invalid candle range")
        return self


class OptionLeg(BaseModel):
    instrument_key: str
    last_price: Decimal | None = Field(default=None, ge=0)
    bid: Decimal | None = Field(default=None, ge=0)
    ask: Decimal | None = Field(default=None, ge=0)
    open_interest: Decimal | None = Field(default=None, ge=0)
    volume: int | None = Field(default=None, ge=0)
    iv: Decimal | None = Field(default=None, ge=0)
    delta: Decimal | None = None
    gamma: Decimal | None = None
    theta: Decimal | None = None
    vega: Decimal | None = None
    lot_size: int | None = None


class OptionRow(BaseModel):
    strike: Decimal = Field(gt=0)
    call: OptionLeg | None
    put: OptionLeg | None


class OptionSnapshot(BaseModel):
    rows: list[OptionRow]
    received_at: AwareDatetime


class MarketDataProvider(Protocol):
    source: Source

    def instruments(self) -> list[InstrumentMetadata]: ...
    def quote(self, key: str) -> Quote: ...
    def candles(self, key: str, interval: Interval, now: datetime) -> list[Candle]: ...
    def options(self, key: str, expiry: date) -> OptionSnapshot: ...
    def session(self, now: datetime, exchange: str = "NSE") -> bool: ...
    def close(self) -> None: ...
