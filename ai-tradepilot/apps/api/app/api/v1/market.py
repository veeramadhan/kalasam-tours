from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import current_session
from app.brokers.base import Index, Interval
from app.schemas.market import MarketInstruments, MarketOptions, MarketOverview

router = APIRouter(prefix="/market", tags=["Market data"], dependencies=[Depends(current_session)])


@router.get("/overview")
def overview(request: Request, index: Index, interval: Interval = "15m") -> MarketOverview:
    return request.app.state.market.overview(index, interval, datetime.now(UTC))


@router.get("/instruments")
def instruments(request: Request, index: Index) -> MarketInstruments:
    return request.app.state.market.instruments(index, datetime.now(UTC))


@router.get("/options")
def options(request: Request, index: Index, expiry: date) -> MarketOptions:
    return request.app.state.market.options(index, expiry, datetime.now(UTC))
