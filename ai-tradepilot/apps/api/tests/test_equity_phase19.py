from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

from sqlalchemy import select

from app.equity import reporting, service
from app.models import User
from app.scanner.service import put
from tests.conftest import PASSWORD, USERNAME
from tests.test_equity_paper import KEY, exit_quote, setup


def test_hindunilvr_gap_and_repeat_exit(monkeypatch):
    now = datetime(2026, 12, 4, 5, tzinfo=UTC)
    entry_at = (now - timedelta(seconds=15)).isoformat()
    position = {
        "instrument": KEY, "symbol": "HINDUNILVR", "qty": 2, "entry": "2000.00",
        "entry_at": entry_at, "entry_reason": "fixture", "entry_fee": "4.00",
        "cost": "4004.00", "risk": "67.67", "stop": "1971.13", "target": "2050",
        "mark": "2000", "mark_at": entry_at,
    }
    stop_proceeds = service.fill(Decimal(position["stop"]), False) * 2
    planned = Decimal(position["cost"]) - stop_proceeds + service.charge(stop_proceeds)
    assert planned == Decimal("67.67")
    portfolio = dict(setup(), cash="6052.98", realized="60.98", position=position)
    provider = Mock()
    provider.quote.return_value = exit_quote(now, "1946.70")
    record = Mock(side_effect=[True, None])
    monkeypatch.setattr(service, "record", record)
    window = now - timedelta(hours=1), now + timedelta(hours=1)
    assert service.monitor_position(None, "owner", provider, portfolio, position, window,
                                    now, service.monotonic(), False, False) == "exited"
    assert portfolio["cash"] == "9940.52"
    trade = record.call_args.args[-1]
    assert trade["pnl"] == "-116.46"
    assert Decimal(trade["exit"]) < Decimal(position["stop"])
    metrics = reporting.analytics([trade])
    assert metrics["performance"]["max_drawdown"] == "116.46"
    assert metrics["performance"]["win_rate"] == 0
    assert metrics["daily_returns"][0]["date"] == "2026-12-04"
    assert metrics["equity_curve"][0]["drawdown"] == "116.46"
    assert {item["dimension"] for item in metrics["breakdown"]} == {
        "stock", "entry_strategy", "holding_duration", "entry_hour_ist", "market_regime",
    }
    assert service.remaining_risk(Decimal(trade["pnl"])) == Decimal("83.54")
    assert service.remaining_risk(Decimal("50")) == Decimal("200")
    result = service.monitor_position(None, "owner", provider, portfolio, position, window,
                                      now, service.monotonic(), False, False)
    assert result == "duplicate_exit_blocked"
    assert portfolio["cash"] == "9940.52"


def test_equity_dashboard_auth_and_separate_balance(api, database, migrated_db):
    client, settings = api
    _, equity_engine, _ = migrated_db
    client.app.state.equity_reader = equity_engine
    owner = database.scalar(select(User.id))
    now = datetime.now(UTC)
    put(database, owner, "eq-paper-state", "portfolio",
        dict(setup(), cash="9940.52", realized="-59.48", heartbeat=now.isoformat()))
    database.commit()
    path = "/api/v1/equity-paper/portfolio"
    assert client.get(path).status_code == 401
    response = client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD},
                           headers={"Origin": settings.frontend_origin})
    assert response.status_code == 200
    response = client.get(path)
    assert response.status_code == 200
    assert response.json()["balance"] == "9940.52"
    assert response.json()["worker_recent"]
    assert client.get("/api/v1/accounts/paper/summary").json()["equity"] == "10000.00"
    assert client.post(path).status_code == 405


def test_periodic_telegram_marks_and_risk(monkeypatch):
    now = datetime(2026, 12, 4, 5, tzinfo=UTC)
    stamp = now.isoformat()
    portfolio = dict(setup(), day="2026-12-04", daily_pnl="-116.46", realized="-59.48",
                     cash="9500.00", position={
                         "symbol": "DEMO", "qty": 2, "entry": "100", "stop": "95", "target": "110",
                         "mark": "102", "mark_at": stamp, "quote_mark_at": stamp,
                         "cost": "200.20", "risk": "10.00",
                     })
    alert = Mock()
    monkeypatch.setattr(reporting, "alert", alert)
    reporting.periodic_update(None, "owner", portfolio, now)
    lines = " ".join(alert.call_args.args[3])
    for value in ("DEMO", "₹102", "Entry ₹100", "stop ₹95", "target ₹110", "Unrealized P&L",
                  "₹-59.48", "₹73.54", "Portfolio balance"):
        assert value in lines
    reporting.periodic_update(None, "owner", portfolio, now + timedelta(seconds=31))
    assert "unavailable" in " ".join(alert.call_args.args[3])
