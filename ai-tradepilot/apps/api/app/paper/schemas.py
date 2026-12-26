from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import UUID4, BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


Price = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=6)]


class Entry(Input):
    instrument_key: str = Field(min_length=1, max_length=96)
    quantity: int = Field(gt=0, le=100000)
    stop: Price
    target: Price | None = None


class EntryRequest(Entry):
    idempotency_key: UUID4


class CloseRequest(Input):
    idempotency_key: UUID4


class KillRequest(Input):
    active: bool
    reason: str = Field(min_length=1, max_length=300, pattern=r"\S")


class Notes(Input):
    notes: str = Field(max_length=2000)


class SettingsUpdate(Input):
    spread_bps: int = Field(ge=1, le=5000)
    freshness_seconds: int = Field(ge=1, le=30)
    slippage_ticks: int = Field(ge=1, le=20)
    brokerage: Decimal = Field(ge=0, le=100, decimal_places=2)
    statutory_bps: int = Field(ge=0, le=500)
    transaction_bps: int = Field(ge=0, le=500)


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class KillView(View):
    killed: bool
    kill_reason: str | None
    kill_at: datetime | None


class RiskView(KillView):
    spread_bps: int
    freshness_seconds: int
    slippage_ticks: int
    brokerage: Decimal
    statutory_bps: int
    transaction_bps: int
    max_trade_risk: Decimal = Decimal("100.00")
    daily_loss_threshold: Decimal = Decimal("200.00")
    max_daily_entries: int = 3
    max_open_positions: int = 1
    automatic_entries: Literal[False] = False


class Estimate(View):
    lot_size: int
    quantity: int
    price: Decimal
    charges: Decimal
    estimated_cost: Decimal
    planned_risk: Decimal
    quote_at: datetime


class FillView(View):
    price: Decimal
    quantity: int
    charges: Decimal
    quote_at: datetime
    executed_at: datetime


class OrderView(View):
    id: UUID
    created_at: datetime
    position_id: UUID | None
    instrument_key: str
    side: str
    status: str
    quantity: int | None
    rejection: str | None
    fill: FillView | None = None


class PositionView(View):
    id: UUID
    instrument_key: str
    symbol: str
    quantity: int
    entry_price: Decimal
    entry_fee: Decimal
    mark: Decimal
    marked_at: datetime
    stop: Decimal
    target: Decimal | None
    opened_at: datetime
    exit_due_at: datetime
    exit_required: str | None
    closed_at: datetime | None
    exit_price: Decimal | None
    exit_fee: Decimal | None
    net_pnl: Decimal | None
    exit_reason: str | None
    notes: str
    unrealized_pnl: Decimal | None = None


class LedgerView(View):
    id: UUID
    created_at: datetime
    kind: str
    amount: Decimal
    cash_after: Decimal
    fill_id: UUID | None


class EventView(View):
    id: UUID
    created_at: datetime
    category: str
    code: str
    detail: str
    position_id: UUID | None


class EquityPoint(View):
    day: date
    opening_equity: Decimal
    closing_equity: Decimal
    drawdown: Decimal
    entries: int


class Performance(View):
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    charges: Decimal
    closed_count: int
    win_rate: Decimal | None
    average_win: Decimal | None
    average_loss: Decimal | None
    max_drawdown: Decimal | None
    equity_history: list[EquityPoint]
