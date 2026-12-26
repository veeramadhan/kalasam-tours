from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, update

from app.api.dependencies import Authenticated, Database, require_csrf
from app.core.exceptions import ApiError
from app.models import PaperDay, PaperEvent, PaperLedger, PaperOrder, PaperPosition, PaperRisk
from app.paper.engine import ZERO, money, position_view
from app.paper.schemas import (
    CloseRequest,
    Entry,
    EntryRequest,
    EquityPoint,
    Estimate,
    EventView,
    KillRequest,
    KillView,
    LedgerView,
    Notes,
    OrderView,
    Performance,
    PositionView,
    RiskView,
    SettingsUpdate,
)

router = APIRouter(prefix="/paper", tags=["Paper trading"])
write = [Depends(require_csrf)]


def context(request: Request, db: Database, active: Authenticated):
    engine = request.app.state.paper
    return engine, engine.account(db, active.user.id)


@router.post("/orders/preview", dependencies=write)
def preview(body: Entry, request: Request, db: Database, active: Authenticated) -> Estimate:
    engine, account = context(request, db, active)
    return engine.estimate(db, account, db.get(PaperRisk, account.id), body)[0]


@router.post("/orders", dependencies=write)
def submit(body: EntryRequest, request: Request, db: Database, active: Authenticated) -> OrderView:
    return request.app.state.paper.submit(db, active.user.id, body)


@router.get("/orders")
def orders(request: Request, db: Database, active: Authenticated) -> list[OrderView]:
    engine, account = context(request, db, active)
    rows = db.scalars(
        select(PaperOrder)
        .where(PaperOrder.account_id == account.id)
        .order_by(PaperOrder.created_at.desc(), PaperOrder.id)
        .limit(100)
    )
    return [engine.order_view(db, order) for order in rows]


@router.get("/positions")
def positions(request: Request, db: Database, active: Authenticated) -> list[PositionView]:
    engine, account = context(request, db, active)
    position = engine.open_position(db, account)
    return [position_view(position)] if position else []


@router.post("/positions/{position_id}/close", dependencies=write)
def close(
    position_id: UUID, body: CloseRequest, request: Request, db: Database, active: Authenticated
) -> OrderView:
    return request.app.state.paper.close(db, active.user.id, position_id, body.idempotency_key)


def closed_positions(db, account_id, limit=None):
    query = select(PaperPosition).where(
        PaperPosition.account_id == account_id, PaperPosition.closed_at.is_not(None)
    )
    return db.scalars(query.order_by(PaperPosition.closed_at.desc()).limit(limit)).all()


@router.get("/trades")
@router.get("/journal")
def trades(request: Request, db: Database, active: Authenticated) -> list[PositionView]:
    _, account = context(request, db, active)
    return [position_view(position) for position in closed_positions(db, account.id, 100)]


@router.put("/journal/{position_id}", dependencies=write)
def journal_note(
    position_id: UUID, body: Notes, request: Request, db: Database, active: Authenticated
) -> PositionView:
    engine = request.app.state.paper
    account = engine.account(db, active.user.id, lock=True)
    position = db.get(PaperPosition, position_id)
    if not position or position.account_id != account.id or not position.closed_at:
        raise ApiError(404, "trade_missing", "Closed paper trade not found.")
    position.notes = body.notes
    view = position_view(position)
    db.commit()
    return view


@router.get("/ledger")
def ledger(request: Request, db: Database, active: Authenticated) -> list[LedgerView]:
    _, account = context(request, db, active)
    return [
        LedgerView.model_validate(row)
        for row in db.scalars(
            select(PaperLedger)
            .where(PaperLedger.account_id == account.id)
            .order_by(PaperLedger.created_at.desc(), PaperLedger.id)
            .limit(100)
        )
    ]


@router.get("/risk")
def risk_settings(request: Request, db: Database, active: Authenticated) -> RiskView:
    _, account = context(request, db, active)
    return RiskView.model_validate(db.get(PaperRisk, account.id))


@router.put("/risk", dependencies=write)
def update_risk(
    body: SettingsUpdate, request: Request, db: Database, active: Authenticated
) -> RiskView:
    engine = request.app.state.paper
    account = engine.account(db, active.user.id, lock=True)
    if engine.open_position(db, account):
        raise ApiError(
            409,
            "position_open",
            "Close the open position before changing execution costs or quote rules.",
        )
    risk = db.get(PaperRisk, account.id)
    for name, value in body.model_dump().items():
        setattr(risk, name, value)
    engine.event(
        db, account, "execution", "settings_updated", "Paper quote rules and costs updated."
    )
    view = RiskView.model_validate(risk)
    db.commit()
    return view


@router.get("/risk/events")
def events(request: Request, db: Database, active: Authenticated) -> list[EventView]:
    _, account = context(request, db, active)
    return [
        EventView.model_validate(row)
        for row in db.scalars(
            select(PaperEvent)
            .where(PaperEvent.account_id == account.id)
            .order_by(PaperEvent.created_at.desc(), PaperEvent.id)
            .limit(100)
        )
    ]


@router.get("/kill-switch")
def kill_status(request: Request, db: Database, active: Authenticated) -> KillView:
    _, account = context(request, db, active)
    return KillView.model_validate(db.get(PaperRisk, account.id))


@router.post("/kill-switch", dependencies=write)
def kill(body: KillRequest, request: Request, db: Database, active: Authenticated) -> KillView:
    engine = request.app.state.paper
    account = engine.account(db, active.user.id, lock=True)
    risk = db.get(PaperRisk, account.id)
    if risk.killed != body.active:
        risk.killed = body.active
        risk.kill_reason = body.reason.strip()
        risk.kill_at = datetime.now(UTC)
        if body.active:
            db.execute(
                update(PaperOrder)
                .where(
                    PaperOrder.account_id == account.id,
                    PaperOrder.side == "BUY",
                    PaperOrder.status == "pending",
                )
                .values(status="cancelled", rejection="kill_switch")
            )
        engine.event(
            db,
            account,
            "risk",
            "kill_activated" if body.active else "kill_released",
            risk.kill_reason,
        )
    view = KillView.model_validate(risk)
    db.commit()
    return view


@router.get("/performance")
def performance(request: Request, db: Database, active: Authenticated) -> Performance:
    engine = request.app.state.paper
    account = engine.account(db, active.user.id, read_lock=not request.app.state.settings.cloud)
    summary = engine.summary(db, account)
    results = [position.net_pnl for position in closed_positions(db, account.id)]
    wins = [price for price in results if price > ZERO]
    losses = [price for price in results if price < ZERO]
    days = db.scalars(
        select(PaperDay).where(PaperDay.account_id == account.id).order_by(PaperDay.day)
    ).all()
    peak = account.initial_capital
    drawdown = ZERO
    for day in days:
        drawdown = max(drawdown, day.drawdown, peak - day.minimum_equity)
        peak = max(peak, day.peak_equity)
    return Performance(
        realized_pnl=summary.realized_pnl,
        unrealized_pnl=summary.unrealized_pnl,
        charges=summary.charges,
        closed_count=len(results),
        win_rate=money(Decimal(len(wins) * 100) / len(results)) if results else None,
        average_win=money(sum(wins, ZERO) / len(wins)) if wins else None,
        average_loss=money(sum(losses, ZERO) / len(losses)) if losses else None,
        max_drawdown=drawdown if days else None,
        equity_history=[EquityPoint.model_validate(day) for day in days],
    )
