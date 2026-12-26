from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.brokers.base import Candle, ProviderError, Quote
from app.brokers.upstox.provider import UpstoxProvider
from app.config import Settings
from app.equity import local, service
from app.scanner.service import STEP

START = datetime(2026, 11, 30, 3, 45, tzinfo=UTC)
DUE = START + STEP
DAY = START.date()
WINDOWS = [(START, START + 5 * STEP)]
KEY = "NSE_EQ|INE000000001"


def setup():
    return {
        "cash": "10000.00", "realized": "0.00", "daily_pnl": "0.00", "entries": 0,
        "last_event_cutoff": None, "day": DAY.isoformat(), "position": None,
    }


def scanner():
    return SimpleNamespace(key=DUE.isoformat(), payload={
        "universe": "nifty50", "scanned": 50, "total": 50, "benchmark_error": None,
        "stocks": [{
            "key": KEY, "symbol": "DEMO",
            "status": "ready", "signal": {
                "direction": "bullish", "strategy": "breakout", "reference_price": "100",
                "timestamp": DUE.isoformat(), "expiry": (DUE + STEP).isoformat(),
                "entry_zone": [99, 101], "stop_loss": 98, "target": 105,
            },
        }],
    })


def candle(opened, received, close):
    price = Decimal(close)
    return Candle(observed_at=opened, received_at=received, open=price, close=price,
                  low=price - 1, high=price + 1, volume=1000)


def quote_at(cutoff):
    return Quote(instrument_key=KEY, price="100.01", observed_at=cutoff + timedelta(seconds=1),
                 received_at=cutoff + timedelta(seconds=1))


def exit_quote(now, price):
    return Quote(instrument_key=KEY, price=price, observed_at=now, received_at=now)


def run(portfolio, provider, now, *, allow_entry=True, telegram=False, quote=None):
    provider.quote = Mock(return_value=quote or quote_at(DUE))
    if now == DUE:
        now += timedelta(seconds=2)
    return service.advance(
        None, "owner", provider, portfolio, WINDOWS, DAY, now, monotonic(),
        START if allow_entry else None, telegram,
    )


def test_whole_share_sizing_respects_cash_and_remaining_daily_risk():
    cash = Decimal("10000")
    qty, entry, risk = service.entry_size(cash, Decimal("30"), Decimal("100"), Decimal("98"))
    assert qty == 13
    assert qty * entry + service.charge(qty * entry) <= cash
    assert risk <= 30
    assert service.entry_size(Decimal("30"), Decimal("100"), Decimal("100"), Decimal("98"))[0] == 0
    assert service.entry_size(cash, Decimal("0"), Decimal("100"), Decimal("98"))[0] == 0


def test_fresh_bullish_entry_is_single_and_gap_loss_can_exceed_planned_risk(monkeypatch):
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    monkeypatch.setattr(service, "kill_active", lambda *_: False)
    write_trade = Mock(return_value=True)
    monkeypatch.setattr(service, "record", write_trade)
    portfolio = setup()
    provider = SimpleNamespace(candle_intraday=Mock())
    assert run(portfolio, provider, DUE) == "entered"
    qty = portfolio["position"]["qty"]
    assert isinstance(qty, int) and portfolio["entries"] == 1
    assert Decimal(portfolio["position"]["risk"]) <= 100
    assert run(portfolio, provider, DUE) == "exit_quote_stale_or_unverified"
    provider.candle_intraday.assert_not_called()

    following = DUE + timedelta(seconds=15)
    assert run(portfolio, provider, following, quote=exit_quote(following, "90")) == "exited"
    assert portfolio["position"] is None
    assert Decimal(portfolio["daily_pnl"]) < -200
    assert write_trade.call_args.args[-1]["exit_reason"] == "stop_loss"
    assert run(portfolio, provider, following) == "monitoring"
    assert write_trade.call_count == 2


def test_ambiguous_and_stale_observations_cannot_exit(monkeypatch):
    monkeypatch.setattr(service, "record", Mock(return_value=True))
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    monkeypatch.setattr(service, "kill_active", lambda *_: False)
    portfolio = setup()
    provider = SimpleNamespace(candle_intraday=Mock())
    assert run(portfolio, provider, DUE + timedelta(seconds=121)) == "monitoring"
    assert run(portfolio, provider, DUE) == "entered"
    following = DUE + service.MONITOR_STEP
    before = portfolio["position"]["mark_at"]
    stale = exit_quote(following - timedelta(seconds=31), "90")
    future = exit_quote(following + timedelta(seconds=5), "90")
    for quote in (stale, future):
        assert run(portfolio, provider, following, quote=quote) == "exit_quote_stale_or_unverified"
    assert portfolio["position"]["mark_at"] == before
    provider.candle_intraday.assert_not_called()


def test_kill_and_daily_entry_limit_block_entries_and_close_flattens(monkeypatch):
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    monkeypatch.setattr(service, "kill_active", lambda *_: True)
    write_event = Mock(return_value=True)
    monkeypatch.setattr(service, "record", write_event)
    portfolio = setup()
    provider = SimpleNamespace(candle_intraday=Mock())
    assert run(portfolio, provider, DUE) == "paused"
    monkeypatch.setattr(service, "kill_active", lambda *_: False)
    portfolio["entries"] = 3
    assert run(portfolio, provider, DUE) == "monitoring"
    portfolio["entries"] = 0
    assert run(portfolio, provider, DUE) == "entered"
    final = WINDOWS[0][1]
    square_off = final - service.MONITOR_STEP
    assert run(portfolio, provider, square_off, quote=exit_quote(square_off, "101")) == "exited"
    assert run(portfolio, provider, final) == "closed"
    assert portfolio["position"] is None
    assert write_event.call_args_list[1].args[-1]["exit_reason"] == "session_close"


def test_bearish_or_incomplete_scan_cannot_open():
    data = scanner()
    data.payload["stocks"][0]["signal"]["direction"] = "bearish"
    assert service.enter(data, Decimal(10000), Decimal(0), DUE, None, None, Mock()) is None
    data.payload["stocks"][0]["signal"]["direction"] = "bullish"
    data.payload["scanned"] = 49
    assert service.enter(data, Decimal(10000), Decimal(0), DUE, None, None, Mock()) is None


def test_conflicting_provider_rows_fail_closed():
    raw = [
        [START.isoformat(), 100, 110, 95, 100, 1000],
        [START.isoformat(), 100, 110, 95, 99, 1000],
    ]
    with pytest.raises(ProviderError, match="malformed_response"):
        UpstoxProvider.parse_candles(raw, DUE, "15m", None)


def test_persisted_position_and_no_fabricated_overnight_exit(migrated_db, database, monkeypatch):
    from sqlalchemy import select

    from app.models import AgentState, User

    _, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    database.add(AgentState(user_id=owner, config={}, runtime={}, mode=service.EQUITY_MODE))
    database.commit()
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    provider = SimpleNamespace(session_windows=lambda *_: WINDOWS, candle_intraday=Mock(),
                               quote=Mock(return_value=quote_at(DUE)))
    decision_at = DUE + timedelta(seconds=2)
    assert service.cycle(engine, provider, now=decision_at, activated_at=START) == "entered"
    assert service.snapshot(database, owner)["position"]["symbol"] == "DEMO"
    result = service.cycle(engine, provider, now=decision_at, activated_at=START)
    assert result == "exit_quote_stale_or_unverified"
    assert service.snapshot(database, owner)["entries"] == 1
    deadline = WINDOWS[0][1] + timedelta(seconds=121)
    assert service.cycle(engine, provider, now=deadline) == "prior_exit_unresolved"
    result = service.snapshot(database, owner)
    assert result["position"] is None
    assert result["unresolved"]["symbol"] == "DEMO"
    assert Decimal(result["cash"]) < 10000
    assert result["trades"] == []
    provider.candle_intraday.assert_not_called()


def test_disabled_entries_and_modeled_buy_target_sell_notifications(monkeypatch):
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    monkeypatch.setattr(service, "kill_active", lambda *_: False)
    monkeypatch.setattr(service, "record", Mock(return_value=True))
    send = Mock()
    monkeypatch.setattr(service, "enqueue", send)
    portfolio = setup()
    provider = SimpleNamespace(candle_intraday=Mock())
    assert run(portfolio, provider, DUE, allow_entry=False, telegram=True) == "monitoring"
    assert portfolio["position"] is None
    send.assert_not_called()
    assert run(portfolio, provider, DUE, telegram=True) == "entered"
    assert portfolio["position"]["simulated"] is True
    following = DUE + service.MONITOR_STEP
    assert run(portfolio, provider, following, allow_entry=False, telegram=True,
               quote=exit_quote(following, "105")) == "exited"
    provider.candle_intraday.assert_not_called()
    _, buy = send.call_args_list[0].args[3:5]
    _, sell = send.call_args_list[1].args[3:5]
    assert all("Simulated NSE equity" in text for text in (buy, sell))
    assert "BUY" in buy and "SELL" in sell and "target" in sell and "P&L" in sell
    assert "Entry charges" in buy and "Remaining cash" in buy and "balance" in buy
    assert "charges" in sell and "Verified quote" in sell and "balance" in sell
    assert Decimal(portfolio["daily_pnl"]) > 0


def test_runner_validates_database_before_connecting():
    settings = Settings(
        postgres_password="local-test-password-1234", environment="development",
        runtime_mode="local", postgres_host="127.0.0.1",
        postgres_database=local.LOCAL_DATABASE,
    )
    local.validate(settings)
    for override in (
        {"postgres_host": "production.example"},
        {"postgres_database": "tradepilot"},
        {"environment": "production"},
        {"runtime_mode": "scheduled-cloud"},
    ):
        with pytest.raises(ValueError, match="dedicated loopback"):
            local.validate(settings.model_copy(update=override))


def test_provider_failure_then_restart_exits_once(migrated_db, database, monkeypatch):
    from sqlalchemy import select

    from app.models import User

    _, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    service.initialize_agent(database, owner, START)
    database.commit()
    monkeypatch.setattr(service, "last_scan", lambda *_: scanner())
    provider = SimpleNamespace(session_windows=lambda *_: WINDOWS,
                               quote=Mock(return_value=quote_at(DUE)))
    assert service.cycle(engine, provider, now=DUE + timedelta(seconds=2),
                         activated_at=START) == "entered"
    provider.quote.side_effect = ProviderError("network_unavailable")
    assert service.cycle(engine, provider, now=DUE + timedelta(seconds=15),
                         activated_at=START) == "network_unavailable"
    before = service.snapshot(database, owner)
    assert before["position"] and not before["trades"]

    restarted_at = DUE + timedelta(seconds=30)
    restarted_provider = SimpleNamespace(session_windows=lambda *_: WINDOWS,
                                         quote=Mock(return_value=exit_quote(restarted_at, "95")))
    assert service.cycle(engine, restarted_provider, now=restarted_at,
                         activated_at=restarted_at) == "exited"
    service.cycle(engine, restarted_provider, now=restarted_at + timedelta(seconds=15),
                  activated_at=restarted_at)
    after = service.snapshot(database, owner)
    assert after["position"] is None
    assert after["entries"] == 1
    assert len(after["trades"]) == 1
