from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class PaperAccountSummary(BaseModel):
    currency: Literal["INR"]
    mode: Literal["paper"]
    initial_capital: Decimal
    cash_balance: Decimal
    available_cash: Decimal
    reserved_buying_power: Decimal
    position_market_value: Decimal
    equity: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    daily_pnl: Decimal
    charges: Decimal
    remaining_daily_risk: Decimal
    open_positions: int
    mark_at: datetime | None
    entry_block: str | None
    killed: bool
    execution_depth_supported: bool
