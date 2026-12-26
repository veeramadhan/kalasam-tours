from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from hashlib import sha256
from uuid import UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.base import IST
from app.core.exceptions import ApiError
from app.models import (
    PaperDay,
    PaperEvent,
    PaperFill,
    PaperLedger,
    PaperOrder,
    PaperPosition,
    PaperRisk,
    TradingAccount,
)
from app.paper.market import ExecutionMarket
from app.paper.schemas import Entry, EntryRequest, Estimate, FillView, OrderView, PositionView
from app.schemas.accounts import PaperAccountSummary
from app.services.accounts import paper_account

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
MAX_RISK = Decimal("100.00")
DAILY_LOSS = Decimal("200.00")
MAX_ENTRIES = 3
EXIT_BUFFER = timedelta(minutes=5)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def reject(code: str, message: str) -> ApiError:
    return ApiError(409, code, message)


def provision(db: Session, account: TradingAccount):
    db.flush()
    db.add_all(
        [
            PaperRisk(account_id=account.id),
            PaperLedger(
                account_id=account.id,
                reference="opening",
                kind="funding",
                amount=account.cash_balance,
                cash_after=account.cash_balance,
            ),
        ]
    )


def position_view(position: PaperPosition) -> PositionView:
    view = PositionView.model_validate(position)
    if position.closed_at is None:
        view.unrealized_pnl = (
            money(position.mark * position.quantity)
            - money(position.entry_price * position.quantity)
            - position.entry_fee
        )
    return view


class PaperEngine:
    def __init__(self, market: ExecutionMarket, clock=lambda: datetime.now(UTC)):
        self.market = market
        self.clock = clock

    account = staticmethod(paper_account)

    def open_position(self, db: Session, account: TradingAccount) -> PaperPosition | None:
        return db.scalar(
            select(PaperPosition).where(
                PaperPosition.account_id == account.id,
                PaperPosition.closed_at.is_(None),
            )
        )

    def event(self, db, account, category, code, detail, position=None):
        db.add(
            PaperEvent(
                account_id=account.id,
                category=category,
                code=code,
                detail=detail[:300],
                position_id=position.id if position else None,
            )
        )

    def day(self, db, account, now, equity, *, create=False):
        date = now.astimezone(IST).date()
        stat = db.get(PaperDay, (account.id, date))
        if stat is None and create:
            previous = db.scalar(
                select(PaperDay)
                .where(
                    PaperDay.account_id == account.id,
                    PaperDay.day < date,
                )
                .order_by(PaperDay.day.desc())
                .limit(1)
            )
            opening = previous.closing_equity if previous else equity
            stat = PaperDay(
                account_id=account.id,
                day=date,
                opening_equity=opening,
                closing_equity=equity,
                peak_equity=opening,
                minimum_equity=opening,
                drawdown=ZERO,
                entries=0,
                breached=False,
            )
            db.add(stat)
        return stat

    def track_equity(self, db, account, day, equity):
        day.closing_equity = equity
        day.minimum_equity = min(day.minimum_equity, equity)
        day.peak_equity = max(day.peak_equity, equity)
        day.drawdown = max(day.drawdown, day.peak_equity - equity)
        if not day.breached and equity <= day.opening_equity - DAILY_LOSS:
            day.breached = True
            self.event(db, account, "risk", "daily_loss", "Daily loss threshold reached.")

    def depth(self, key, risk, quantity, *, entry):
        quote = self.market.depth(key)
        if quote.source != "upstox":
            raise reject("offline_source", "Synthetic and offline pricing is ineligible.")
        if not quote.connected or quote.instrument_key != key:
            raise reject("unverified_depth", "The instrument depth is disconnected or unverified.")
        if quote.exchange_at is None or quote.exchange_at.utcoffset() is None:
            raise reject(
                "missing_exchange_time", "Executable depth has no verified exchange timestamp."
            )
        age = self.clock() - quote.exchange_at
        if not timedelta(0) <= age <= timedelta(seconds=risk.freshness_seconds):
            raise reject("stale_quote", "Executable depth is stale or has a future timestamp.")
        bid, ask = quote.bid, quote.ask
        if (
            bid is None
            or ask is None
            or not bid.is_finite()
            or not ask.is_finite()
            or bid <= 0
            or ask <= 0
        ):
            raise reject("missing_depth", "Positive executable bid and ask are required.")
        if ask < bid:
            raise reject("crossed_depth", "Executable bid and ask are crossed.")
        if entry and (ask - bid) * 10000 > (ask + bid) / 2 * risk.spread_bps:
            raise reject("wide_spread", "The bid/ask spread exceeds the configured maximum.")
        size = quote.ask_size if entry else quote.bid_size
        if size is not None and size < quantity:
            raise reject(
                "insufficient_liquidity", "Displayed liquidity is below the requested quantity."
            )
        return quote

    @staticmethod
    def fee(risk, price, quantity):
        fee = (
            risk.brokerage + price * quantity * (risk.statutory_bps + risk.transaction_bps) / 10000
        )
        return fee.quantize(CENT, rounding=ROUND_CEILING)

    @staticmethod
    def price(risk, price, tick, *, entry):
        rounding = ROUND_CEILING if entry else ROUND_FLOOR
        units = (price / tick).to_integral_value(rounding=rounding)
        return tick * (units + (risk.slippage_ticks if entry else -risk.slippage_ticks))

    def estimate(self, db, account, risk, body: Entry):
        now = self.clock()
        if risk.killed:
            raise reject("kill_switch", "New entries are blocked by the kill switch.")
        position = self.open_position(db, account)
        if position:
            if position.exit_required or now >= position.exit_due_at:
                raise reject("exit_required", "The open position requires an executable exit.")
            raise reject("position_limit", "Only one long position can be open.")
        day = self.day(db, account, now, account.cash_balance)
        if day and (day.breached or account.cash_balance <= day.opening_equity - DAILY_LOSS):
            raise reject("daily_loss", "The daily loss threshold has been reached.")
        if day and day.entries >= MAX_ENTRIES:
            raise reject("daily_entries", "The daily entry limit has been reached.")
        end = self.market.session_end(now)
        if end is None:
            raise reject("market_closed", "The NSE derivatives session is closed.")
        exit_due = end - EXIT_BUFFER
        if now >= exit_due:
            raise reject("session_ending", "New entries stop five minutes before session close.")
        contract, instrument_id = self.market.contract(body.instrument_key, now)
        if body.quantity % contract.lot_size:
            raise reject("invalid_lot", f"Quantity must be a multiple of {contract.lot_size}.")
        if body.stop % contract.tick_size or (
            body.target is not None and body.target % contract.tick_size
        ):
            raise reject(
                "invalid_tick", f"Stop and target must use tick size {contract.tick_size}."
            )
        quote = self.depth(body.instrument_key, risk, body.quantity, entry=True)
        now = self.clock()
        if now >= exit_due:
            raise reject("session_ending", "New entries stop five minutes before session close.")
        price = self.price(risk, quote.ask, contract.tick_size, entry=True)
        if body.stop >= quote.bid or (body.target is not None and body.target <= price):
            raise reject(
                "invalid_exit_levels", "Stop must be below the current bid and target above entry."
            )
        stop_price = max(ZERO, self.price(risk, body.stop, contract.tick_size, entry=False))
        charges = self.fee(risk, price, body.quantity)
        stop_fee = self.fee(risk, stop_price, body.quantity)
        cost = money(price * body.quantity) + charges
        planned = cost - money(stop_price * body.quantity) + stop_fee
        if cost + risk.brokerage > account.cash_balance:
            raise reject(
                "buying_power", "Available cash cannot fund the quantity and estimated charges."
            )
        if planned > MAX_RISK:
            raise reject(
                "trade_risk",
                "Planned loss including estimated charges and slippage exceeds INR 100.",
            )
        available_risk = (
            DAILY_LOSS + min(ZERO, account.cash_balance - day.opening_equity) if day else DAILY_LOSS
        )
        if planned > available_risk:
            raise reject("remaining_risk", "Planned loss exceeds the remaining daily risk budget.")
        estimate = Estimate(
            lot_size=contract.lot_size,
            quantity=body.quantity,
            price=price,
            charges=charges,
            estimated_cost=cost,
            planned_risk=planned,
            quote_at=quote.exchange_at,
        )
        return estimate, contract, instrument_id, quote, now, exit_due

    def order_view(self, db, order):
        view = OrderView.model_validate(order)
        fill = db.scalar(select(PaperFill).where(PaperFill.order_id == order.id))
        view.fill = FillView.model_validate(fill) if fill else None
        return view

    def existing(self, db, account, key, fingerprint):
        order = db.scalar(
            select(PaperOrder).where(
                PaperOrder.account_id == account.id,
                PaperOrder.idempotency_key == key,
            )
        )
        if order and order.fingerprint != fingerprint:
            raise reject(
                "idempotency_conflict",
                "The idempotency key already belongs to a different request.",
            )
        return order

    @staticmethod
    def fingerprint(payload):
        return sha256(payload.encode()).hexdigest()

    def record_fill(self, db, account, order, price, fee, quote_at, now, delta):
        db.add(order)
        db.flush()
        fill = PaperFill(
            order_id=order.id,
            quantity=order.quantity,
            price=price,
            charges=fee,
            quote_at=quote_at,
            executed_at=now,
        )
        db.add(fill)
        db.flush()
        account.cash_balance += delta
        db.add(
            PaperLedger(
                account_id=account.id,
                fill_id=fill.id,
                reference=str(fill.id),
                kind=order.side.lower(),
                amount=delta,
                cash_after=account.cash_balance,
            )
        )

    def submit(self, db: Session, user_id: UUID, body: EntryRequest):
        account = self.account(db, user_id, lock=True)
        entry = Entry.model_validate(body.model_dump(exclude={"idempotency_key"}))
        fingerprint = self.fingerprint(entry.model_dump_json())
        existing = self.existing(db, account, body.idempotency_key, fingerprint)
        if existing:
            return self.order_view(db, existing)
        risk = db.get(PaperRisk, account.id)
        order = PaperOrder(
            account_id=account.id,
            idempotency_key=body.idempotency_key,
            fingerprint=fingerprint,
            instrument_key=body.instrument_key,
            quantity=body.quantity,
            side="BUY",
            status="filled",
        )
        try:
            estimate, contract, instrument_id, quote, now, exit_due = self.estimate(
                db, account, risk, entry
            )
        except ApiError as error:
            order.status, order.rejection = "rejected", error.code
            db.add(order)
            self.event(db, account, "risk", error.code, str(error))
        else:
            day = self.day(db, account, now, account.cash_balance, create=True)
            position = PaperPosition(
                account_id=account.id,
                instrument_id=instrument_id,
                instrument_key=body.instrument_key,
                symbol=contract.symbol,
                tick_size=contract.tick_size,
                quantity=body.quantity,
                entry_price=estimate.price,
                entry_fee=estimate.charges,
                stop=body.stop,
                target=body.target,
                mark=quote.bid,
                marked_at=quote.exchange_at,
                opened_at=now,
                exit_due_at=exit_due,
            )
            db.add(position)
            db.flush()
            order.position_id = position.id
            self.record_fill(
                db,
                account,
                order,
                estimate.price,
                estimate.charges,
                quote.exchange_at,
                now,
                -estimate.estimated_cost,
            )
            day.entries += 1
            self.track_equity(
                db, account, day, account.cash_balance + money(quote.bid * body.quantity)
            )
            self.event(
                db, account, "execution", "entry_filled", "Simulated long entry filled.", position
            )
        db.flush()
        view = self.order_view(db, order)
        db.commit()
        return view

    def require_exit(self, db, account, position, reason, error):
        if position.exit_required is None:
            position.exit_required = reason
            self.event(db, account, "critical", error.code, str(error), position)

    def close(self, db, user_id, position_id, key):
        account = self.account(db, user_id, lock=True)
        fingerprint = self.fingerprint(f"close:{position_id}")
        existing = self.existing(db, account, key, fingerprint)
        if existing:
            return self.order_view(db, existing)
        position = db.get(PaperPosition, position_id)
        if not position or position.account_id != account.id:
            raise ApiError(404, "position_missing", "Paper position not found.")
        if position.closed_at:
            raise reject("position_closed", "The paper position is already closed.")
        risk = db.get(PaperRisk, account.id)
        view = self.try_exit(
            db, account, position, risk, position.exit_required or "manual", key, fingerprint
        )
        db.commit()
        return view

    def try_exit(
        self,
        db,
        account,
        position,
        risk,
        reason,
        key,
        fingerprint,
        quote=None,
        *,
        supervised=False,
        session_end=None,
    ):
        order = PaperOrder(
            account_id=account.id,
            position_id=position.id,
            idempotency_key=key,
            fingerprint=fingerprint,
            instrument_key=position.instrument_key,
            side="SELL",
            status="filled",
            quantity=position.quantity,
        )
        try:
            if quote is None:
                session_end = self.market.session_end(self.clock())
                if session_end is None:
                    raise reject(
                        "market_closed",
                        "No executable exit is available outside the derivatives session.",
                    )
                quote = self.depth(position.instrument_key, risk, position.quantity, entry=False)
            now = self.clock()
            if session_end is None or now >= session_end:
                raise reject(
                    "market_closed", "The derivatives session ended before the exit could fill."
                )
            price = self.price(risk, quote.bid, position.tick_size, entry=False)
            if price <= 0:
                raise reject(
                    "invalid_exit_price",
                    "The bid cannot support a positive tick-rounded simulated exit.",
                )
            fee = self.fee(risk, price, position.quantity)
            delta = money(price * position.quantity) - fee
            if account.cash_balance + delta < 0:
                raise reject("exit_charges", "The exit cannot be posted without borrowing.")
        except ApiError as error:
            self.require_exit(db, account, position, reason, error)
            if supervised:
                return None
            order.status, order.rejection = "rejected", error.code
            db.add(order)
            self.event(db, account, "risk", error.code, str(error), position)
        else:
            day = self.day(
                db,
                account,
                now,
                account.cash_balance + money(position.mark * position.quantity),
                create=True,
            )
            self.record_fill(db, account, order, price, fee, quote.exchange_at, now, delta)
            position.closed_at, position.exit_price, position.exit_fee = now, price, fee
            position.exit_reason, position.exit_required = reason, None
            position.net_pnl = (
                delta - money(position.entry_price * position.quantity) - position.entry_fee
            )
            self.track_equity(db, account, day, account.cash_balance)
            self.event(
                db,
                account,
                "execution",
                "exit_filled",
                f"Simulated exit filled: {reason}.",
                position,
            )
        db.flush()
        return self.order_view(db, order)

    def monitor(self, db, user_id):
        account = self.account(db, user_id, lock=True)
        position = self.open_position(db, account)
        if not position:
            return
        risk = db.get(PaperRisk, account.id)
        now = self.clock()
        reason = position.exit_required or ("session_end" if now >= position.exit_due_at else None)
        try:
            session_end = self.market.session_end(now)
            if session_end is None:
                raise reject(
                    "market_closed",
                    "The open position has no executable exit outside the derivatives session.",
                )
            quote = self.depth(position.instrument_key, risk, position.quantity, entry=False)
        except ApiError as error:
            self.require_exit(db, account, position, reason or "feed_unavailable", error)
        else:
            day = self.day(
                db,
                account,
                now,
                account.cash_balance + money(position.mark * position.quantity),
                create=True,
            )
            position.mark, position.marked_at = quote.bid, quote.exchange_at
            self.track_equity(
                db, account, day, account.cash_balance + money(quote.bid * position.quantity)
            )
            if reason is None:
                if quote.bid <= position.stop:
                    reason = "stop_loss"
                elif position.target is not None and quote.bid >= position.target:
                    reason = "target"
            if reason:
                key = uuid5(position.id, "supervised-close")
                self.try_exit(
                    db,
                    account,
                    position,
                    risk,
                    reason,
                    key,
                    self.fingerprint(f"close:{position.id}"),
                    quote,
                    supervised=True,
                    session_end=session_end,
                )
        db.commit()

    def summary(self, db, account):
        position = self.open_position(db, account)
        risk = db.get(PaperRisk, account.id)
        value = money(position.mark * position.quantity) if position else ZERO
        equity = account.cash_balance + value
        day = self.day(db, account, self.clock(), equity)
        pnl = equity - day.opening_equity if day else ZERO
        realized = db.scalar(
            select(func.coalesce(func.sum(PaperPosition.net_pnl), ZERO)).where(
                PaperPosition.account_id == account.id,
            )
        )
        charges = db.scalar(
            select(func.coalesce(func.sum(PaperFill.charges), ZERO))
            .join(PaperOrder)
            .where(PaperOrder.account_id == account.id)
        )
        block = (
            "kill_switch"
            if risk.killed
            else "exit_required"
            if position and (position.exit_required or self.clock() >= position.exit_due_at)
            else "position_limit"
            if position
            else None
        )
        if not block and day:
            block = (
                "daily_loss"
                if day.breached
                else "daily_entries"
                if day.entries >= MAX_ENTRIES
                else None
            )
        return PaperAccountSummary(
            currency="INR",
            mode="paper",
            initial_capital=account.initial_capital,
            cash_balance=account.cash_balance,
            available_cash=account.cash_balance,
            reserved_buying_power=ZERO,
            position_market_value=value,
            equity=equity,
            realized_pnl=money(realized),
            unrealized_pnl=position_view(position).unrealized_pnl if position else ZERO,
            daily_pnl=pnl,
            charges=money(charges),
            remaining_daily_risk=ZERO
            if day and day.breached
            else max(ZERO, DAILY_LOSS + min(ZERO, pnl)),
            open_positions=int(position is not None),
            mark_at=position.marked_at if position else None,
            entry_block=block,
            killed=risk.killed,
            execution_depth_supported=self.market.depth_supported,
        )
