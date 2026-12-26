from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.brokers.base import IST, Index, Interval

Strategy = Literal["ema", "opening-range", "mean-reversion", "previous-day", "vwap"]
Money = Annotated[Decimal, Field(gt=0, le=1_000_000, decimal_places=2)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Window(Input):
    index: Index
    interval: Interval
    start: date
    end: date

    @model_validator(mode="after")
    def date_limits(self):
        if not date(2022, 1, 1) <= self.start <= self.end < datetime.now(IST).date():
            raise ValueError("Use completed IST dates from January 2022 onward.")
        if (self.end - self.start).days >= 366:
            raise ValueError("A window can contain at most 366 calendar days.")
        return self


class Parameters(Input):
    stop_atr: Decimal = Field(default=Decimal("1.0"), ge=Decimal(".25"), le=5, decimal_places=2)
    target_r: Decimal | None = Field(
        default=Decimal("2"), ge=Decimal(".5"), le=10, decimal_places=2
    )
    opening_bars: int = Field(default=2, ge=1, le=5)
    rsi_threshold: int = Field(default=35, ge=15, le=45)


class Backtest(Window):
    strategy: Strategy
    mode: Literal["index", "options"] = "index"
    parameters: Parameters | None = None
    capital: Money = Decimal("10000")
    trade_risk: Money = Decimal("100")
    daily_loss: Money = Decimal("200")
    max_entries: int = Field(default=3, ge=1, le=3)
    brokerage: Decimal = Field(default=Decimal(0), ge=0, le=100, decimal_places=2)
    charges_bps: int = Field(default=10, ge=0, le=500)
    slippage_bps: int = Field(default=2, ge=0, le=500)

    @model_validator(mode="after")
    def risk_bounds(self):
        if self.trade_risk > min(self.capital, self.daily_loss) or self.daily_loss > self.capital:
            raise ValueError("Risk limits must fit within starting capital and the daily budget.")
        return self


class JobView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    kind: str
    status: str
    config: dict
    progress: int
    error: str | None
    cancel_requested: bool
