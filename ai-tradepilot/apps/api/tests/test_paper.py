from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.brokers.base import INDEX_KEYS, IST, InstrumentMetadata
from app.core.exceptions import ApiError
from app.models import (
    Instrument,
    PaperDay,
    PaperEvent,
    PaperFill,
    PaperLedger,
    PaperOrder,
    PaperPosition,
    PaperRisk,
    TradingAccount,
)
from app.paper.engine import PaperEngine
from app.paper.market import Depth
from app.paper.schemas import EntryRequest
from tests.test_phase2 import login

D = Decimal
KEY = "NSE_FO|100"
PATH = "/api/v1/paper"


class Market:
    depth_supported = True

    def __init__(self, instrument):
        self.now = datetime(2026, 11, 24, 5, tzinfo=UTC)
        self.end = self.now + timedelta(hours=5)
        self.instrument = instrument
        self.bid, self.ask = D("20.00"), D("20.05")
        self.timestamp = True
        self.age = 0
        self.source = "upstox"
        self.connected = True
        self.size = 10000
        self.lot = 65

    def contract(self, key, now):
        return InstrumentMetadata(
            provider_key=KEY,
            symbol="NIFTY PAPER FIXTURE CE",
            underlying_key=INDEX_KEYS["nifty"],
            expiry=now.astimezone(IST).date(),
            option_side="CE",
            lot_size=self.lot,
            tick_size=D(".05"),
        ), self.instrument

    def session_end(self, now):
        return self.end if self.end and now < self.end else None

    def depth(self, key):
        return Depth(
            key,
            self.source,
            self.connected,
            self.now - timedelta(seconds=self.age) if self.timestamp else None,
            self.bid,
            self.ask,
            self.size,
            self.size,
        )


@pytest.fixture
def paper(api, database):
    instrument = database.scalar(select(Instrument).where(Instrument.provider_key == KEY))
    if not instrument:
        instrument = Instrument(exchange="NSE", symbol="NIFTY PAPER FIXTURE CE", provider_key=KEY)
        database.add(instrument)
        database.commit()
    market = Market(instrument.id)
    client, settings = api
    engine = PaperEngine(market, lambda: market.now)
    client.app.state.paper = engine
    headers = {
        "Origin": settings.frontend_origin,
        "X-CSRF-Token": login(client, settings).json()["csrf_token"],
    }
    return client, headers, market, engine


def entry(**updates):
    return {
        "instrument_key": KEY,
        "quantity": 65,
        "stop": "19.50",
        "target": "21.00",
        "idempotency_key": str(uuid4()),
        **updates,
    }


def submit(paper, **updates):
    client, headers, _, _ = paper
    response = client.post(f"{PATH}/orders", json=entry(**updates), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def exit_trade(paper, position, key=None):
    client, headers, _, _ = paper
    return client.post(
        f"{PATH}/positions/{position}/close",
        headers=headers,
        json={"idempotency_key": str(key or uuid4())},
    )


def test_funding_preview_revalidation_execution_and_reconciliation(paper, database):
    client, headers, market, _ = paper
    account = client.get("/api/v1/accounts/paper/summary").json()
    assert account["available_cash"] == account["equity"] == "10000.00"
    assert account["reserved_buying_power"] == "0.00"
    request = entry()
    estimate = client.post(
        f"{PATH}/orders/preview",
        headers=headers,
        json={k: v for k, v in request.items() if k != "idempotency_key"},
    )
    assert estimate.status_code == 200
    assert D(estimate.json()["price"]) == D("20.10")
    market.age = 10
    assert (
        client.post(f"{PATH}/orders", json=request, headers=headers).json()["rejection"]
        == "stale_quote"
    )
    market.age = 0
    result = submit(paper)
    assert result["status"] == "filled"
    assert D(result["fill"]["charges"]) == D("1.31")
    position = client.get(f"{PATH}/positions").json()[0]
    assert D(position["mark"]) == D("20.00") and position["stop"] == "19.500000"
    closed = exit_trade(paper, result["position_id"]).json()
    assert D(closed["fill"]["price"]) == D("19.95")
    assert len(client.get(f"{PATH}/orders").json()) == 3
    journal = client.get(f"{PATH}/journal").json()
    assert journal[0]["exit_reason"] == "manual"
    note = client.put(
        f"{PATH}/journal/{journal[0]['id']}", json={"notes": "Liquidation test"}, headers=headers
    )
    assert note.json()["notes"] == "Liquidation test"
    performance = client.get(f"{PATH}/performance").json()
    assert performance["closed_count"] == 1 and D(performance["average_loss"]) < 0
    balance = client.get("/api/v1/accounts/paper/summary").json()
    assert D(balance["cash_balance"]) == D("10000.00") + D(balance["realized_pnl"])
    amounts = database.scalars(select(PaperLedger.amount)).all()
    assert len(amounts) == 3 and sum(amounts) == D(balance["cash_balance"])
    assert (
        database.scalar(
            select(func.count())
            .select_from(PaperLedger)
            .where(
                PaperLedger.reference == "opening",
            )
        )
        == 1
    )
    with pytest.raises(DBAPIError, match="append-only"):
        database.execute(text("UPDATE paper_ledger SET amount = 0"))
    database.rollback()


@pytest.mark.parametrize(
    ("attributes", "payload", "code"),
    [
        ({}, {"quantity": 64}, "invalid_lot"),
        ({}, {"quantity": 520}, "buying_power"),
        ({}, {"stop": "17.00"}, "trade_risk"),
        ({"end": None}, {}, "market_closed"),
        ({"age": 8}, {}, "stale_quote"),
        ({"age": -1}, {}, "stale_quote"),
        ({"timestamp": False}, {}, "missing_exchange_time"),
        ({"bid": None}, {}, "missing_depth"),
        ({"ask": None}, {}, "missing_depth"),
        ({"ask": D("30")}, {}, "wide_spread"),
        ({"ask": D("19")}, {}, "crossed_depth"),
        ({"source": "offline"}, {}, "offline_source"),
        ({"connected": False}, {}, "unverified_depth"),
        ({"size": 50}, {}, "insufficient_liquidity"),
    ],
)
def test_rejections(paper, database, attributes, payload, code):
    _, _, market, _ = paper
    for key, value in attributes.items():
        setattr(market, key, value)
    order = submit(paper, **payload)
    assert order["status"] == "rejected" and order["rejection"] == code and not order["fill"]
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 0
    assert database.scalar(select(TradingAccount.cash_balance)) == D(10000)


def test_simultaneous_position_and_fourth_entry(paper):
    first = submit(paper)
    assert submit(paper)["rejection"] == "position_limit"
    exit_trade(paper, first["position_id"])
    for _ in range(2):
        next_order = submit(paper)
        assert next_order["status"] == "filled"
        exit_trade(paper, next_order["position_id"])
    assert submit(paper)["rejection"] == "daily_entries"


def test_daily_loss_gap_and_stop(paper, database):
    client, _, market, engine = paper
    order = submit(paper)
    market.bid, market.ask = D("15.01"), D("15.05")
    engine.monitor(database, database.scalar(select(TradingAccount.user_id)))
    history = client.get(f"{PATH}/trades").json()
    assert history[0]["id"] == order["position_id"]
    assert history[0]["exit_reason"] == "stop_loss"
    assert D(history[0]["exit_price"]) == D("14.95")
    assert D(history[0]["net_pnl"]) < -200
    assert submit(paper)["rejection"] == "daily_loss"
    assert database.scalar(select(PaperDay.breached)) is True


def test_target_and_persistent_kill_allow_exit(paper, database):
    client, headers, market, engine = paper
    opened = submit(paper)
    assert client.post(
        f"{PATH}/kill-switch", headers=headers, json={"active": True, "reason": "Test freeze"}
    ).json()["killed"]
    assert submit(paper)["rejection"] == "kill_switch"
    market.bid, market.ask = D("21.01"), D("21.10")
    engine.monitor(database, database.scalar(select(TradingAccount.user_id)))
    result = client.get(f"{PATH}/trades").json()[0]
    assert result["id"] == opened["position_id"]
    assert result["exit_reason"] == "target"
    assert database.scalar(select(PaperRisk.killed)) is True
    assert not client.post(
        f"{PATH}/kill-switch", headers=headers, json={"active": False, "reason": "Resume"}
    ).json()["killed"]


def test_session_exit_recovery_without_fabrication(paper, database):
    client, _, market, engine = paper
    submit(paper)
    owner = database.scalar(select(TradingAccount.user_id))
    market.now = market.end - timedelta(minutes=4)
    market.connected = False
    engine.monitor(database, owner)
    assert client.get(f"{PATH}/positions").json()[0]["exit_required"] == "session_end"
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 1
    assert submit(paper)["rejection"] == "exit_required"
    market.now = market.end
    restarted = PaperEngine(market, lambda: market.now)
    restarted.monitor(database, owner)
    assert client.get(f"{PATH}/positions").json()[0]["exit_required"] == "session_end"
    market.now += timedelta(days=1)
    market.end = market.now + timedelta(hours=3)
    market.connected = True
    restarted.monitor(database, owner)
    assert client.get(f"{PATH}/positions").json() == []
    assert client.get(f"{PATH}/trades").json()[0]["exit_reason"] == "session_end"
    restarted.monitor(database, owner)
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 2
    assert (
        database.scalar(
            select(func.count())
            .select_from(PaperEvent)
            .where(
                PaperEvent.category == "critical",
            )
        )
        == 1
    )


def test_duplicate_and_concurrent_submit_close(paper, database, migrated_db):
    _, _, _, engine = paper
    _, db_engine, _ = migrated_db
    owner = database.scalar(select(TradingAccount.user_id))
    first = EntryRequest.model_validate(entry())
    second = EntryRequest.model_validate(entry())

    def buy(request):
        with Session(db_engine) as db:
            return engine.submit(db, owner, request)

    with ThreadPoolExecutor(max_workers=3) as workers:
        outcomes = list(workers.map(buy, [first, first, second]))
    assert outcomes[0] == outcomes[1]
    assert {order.status for order in outcomes} == {"filled", "rejected"}
    position = next(order.position_id for order in outcomes if order.status == "filled")
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 1
    close_key = uuid4()

    def close(key):
        with Session(db_engine) as db:
            try:
                return engine.close(db, owner, position, key)
            except ApiError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=3) as workers:
        outcomes = list(workers.map(close, [close_key, close_key, uuid4()]))
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 2
    assert database.scalar(select(func.count()).select_from(PaperPosition)) == 1
    assert database.scalar(select(func.count()).select_from(PaperOrder)) == 3
    if outcomes[0] == "position_closed":
        assert outcomes[1] == "position_closed" and outcomes[2].status == "filled"
    else:
        assert outcomes[0] == outcomes[1] and outcomes[2] == "position_closed"


def test_failure_rolls_back_partial_transaction(paper, database, migrated_db, monkeypatch):
    _, _, _, engine = paper
    _, db_engine, _ = migrated_db
    owner = database.scalar(select(TradingAccount.user_id))
    original = engine.record_fill

    def fail_after_writes(*args):
        original(*args)
        raise RuntimeError("injected rollback")

    monkeypatch.setattr(engine, "record_fill", fail_after_writes)
    body = EntryRequest.model_validate(entry())
    with pytest.raises(RuntimeError, match="injected rollback"), Session(db_engine) as db:
        engine.submit(db, owner, body)
    assert database.scalar(select(func.count()).select_from(PaperFill)) == 0
    assert database.scalar(select(func.count()).select_from(PaperPosition)) == 0
    assert database.scalar(select(func.count()).select_from(PaperOrder)) == 0
    assert database.scalar(select(TradingAccount.cash_balance)) == D(10000)
    monkeypatch.setattr(engine, "record_fill", original)
    with Session(db_engine) as db:
        assert engine.submit(db, owner, body).status == "filled"


def test_all_writes_require_session_origin_and_csrf(api):
    client, settings = api
    assert client.get(f"{PATH}/ledger").status_code == 401
    assert client.post(f"{PATH}/orders", json=entry()).status_code == 401
    token = login(client, settings).json()["csrf_token"]
    assert (
        client.post(
            f"{PATH}/orders", json=entry(), headers={"Origin": settings.frontend_origin}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{PATH}/orders",
            json=entry(),
            headers={"Origin": "https://invalid.example", "X-CSRF-Token": token},
        ).status_code
        == 403
    )
    response = client.post(
        f"{PATH}/orders",
        json=entry(),
        headers={"Origin": settings.frontend_origin, "X-CSRF-Token": token},
    )
    assert response.json()["rejection"] == "offline_source"
    reserved = str(uuid5(NAMESPACE_URL, "supervised-close"))
    invalid = client.post(
        f"{PATH}/orders",
        json=entry(idempotency_key=reserved),
        headers={"Origin": settings.frontend_origin, "X-CSRF-Token": token},
    )
    assert invalid.status_code == 422
