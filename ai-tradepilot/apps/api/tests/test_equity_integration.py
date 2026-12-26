from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from app.brokers.base import Quote
from app.equity import local, service
from app.equity.local import LocalSettings
from app.intelligence import evidence
from app.models import AgentState, TelegramDelivery, User
from app.scanner.service import BENCHMARK, Pacer, last_scan, put, scan
from tests.test_equity_paper import exit_quote, quote_at, scanner
from tests.test_scanner import NOW, STEP, bars, instrument, windows


@pytest.mark.parametrize("scenario", [
    "target", "stop_loss", "session_close", "stale", "missing_reference", "missing_quote",
])
def test_scanner_to_local_equity(migrated_db, database, monkeypatch, scenario):
    settings, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    put(database, owner, "stock-config", "settings", {"threshold": 50})
    service.initialize_agent(database, owner, NOW)
    database.commit()
    assert database.get(AgentState, owner).mode == service.EQUITY_MODE
    assert not LocalSettings().local_equity_auto_entries

    listings = [instrument(i) for i in range(1, 51)]
    monkeypatch.setattr("app.scanner.service.constituents",
                        lambda _: {item["isin"]: "Industry" for item in listings})
    monkeypatch.setattr(Pacer, "call", lambda self, job, *args, **kw: job(*args, **kw))

    def full_quotes(_path, *, params):
        return {key: {"instrument_token": key, "timestamp": NOW.isoformat(), "depth": {
            "buy": [{"quantity": 5, "price": 100}], "sell": [{"quantity": 5, "price": 100.02}],
        }} for key in params["instrument_key"].split(",")}, NOW

    def trending(key, day):
        gain = Decimal(".04") if key == BENCHMARK else Decimal(".24")
        for index, row in enumerate(bars(day)):
            price = Decimal(250) + gain * ((day - NOW.date()).days * 25 + index)
            yield row.model_copy(update={
                "open": price, "high": price + 1, "low": price - 1, "close": price,
            })

    def past(key, _interval, first, last, _when):
        return [bar for n in range((last - first).days + 1)
                for bar in trending(key, first + timedelta(days=n))]

    def intraday(key, _interval, day, _when):
        return list(trending(key, day))

    provider = SimpleNamespace(
        client=SimpleNamespace(master=lambda suspended=False: [] if suspended else listings,
                               api=full_quotes, usage=dict),
        session_windows=lambda stamp, _: windows(stamp.date()),
        candle_history=past,
        candle_intraday=intraday,
    )
    assert scan(engine, provider, settings, now=NOW, local_nifty50=True,
                capture_intelligence=True)["scanned"] == 50
    originals = list(evidence.daily(database, owner, evidence.SIGNAL, NOW.date()))
    assert originals and originals[0].payload["strategy_version"] == evidence.VERSION
    saved = last_scan(database, owner)
    cutoff = saved.payload["cutoff"]
    candidate = next(row for row in saved.payload["stocks"]
                     if row["signal"] and row["signal"]["direction"] == "bullish")
    assert "price" not in candidate
    ref = Decimal(candidate["signal"]["reference_price"])
    due = NOW - timedelta(minutes=1)
    assert cutoff == due.astimezone(UTC).isoformat()
    if scenario == "missing_reference":
        # Model a snapshot persisted before the additive contract change.
        for row in saved.payload["stocks"]:
            if row["signal"]:
                row["signal"].pop("reference_price")
        put(database, owner, "stock-scan", cutoff, saved.payload)
        database.commit()

    quote_time = due + timedelta(seconds=55)
    provider.quote = Mock(side_effect=lambda key: Quote(
        instrument_key=key, price=ref + Decimal(".01"),
        observed_at=None if scenario == "missing_quote" else quote_time,
        received_at=quote_time,
    ))
    provider.candle_intraday = Mock()
    assert service.cycle(engine, provider, now=NOW, activated_at=due,
                         capture_intelligence=True) == "monitoring"
    provider.quote.assert_not_called()
    activation = due - STEP
    if scenario == "stale":
        status = service.cycle(engine, provider, now=NOW + STEP, activated_at=activation)
        assert status == "no_entry"
        provider.quote.assert_not_called()
        return
    if scenario in {"missing_reference", "missing_quote"}:
        expected = {"missing_reference": "signal_reference_or_levels_missing",
                    "missing_quote": "quote_stale_or_unverified"}[scenario]
        for _ in range(2):
            assert service.cycle(engine, provider, now=NOW, activated_at=activation,
                                 telegram=True) == "no_entry"
        rejection = list(database.scalars(service.records(owner, "eq-paper-reject")))
        assert rejection and {row.payload["reason"] for row in rejection} == {expected}
        assert len(rejection) == len({row.payload["symbol"] for row in rejection})
        alerts = list(database.scalars(select(TelegramDelivery.message).where(
            TelegramDelivery.kind == "stock_equity",
        )))
        alerts = [alert for alert in alerts if "BUY rejected" in alert]
        assert len(alerts) == len(rejection)
        assert all("BUY rejected" in alert and "Quantity 0" in alert for alert in alerts)
        assert all("entry not executed" in alert and "charges ₹0.00" in alert
                   for alert in alerts)
        assert all("Remaining cash" in alert and "balance" in alert for alert in alerts)
        if scenario == "missing_reference":
            provider.quote.assert_not_called()
        return

    assert service.cycle(engine, provider, now=NOW, activated_at=activation,
                         telegram=True, capture_intelligence=True) == "entered"
    decisions = [row.payload for row in evidence.daily(database, owner, evidence.DECISION,
                                                       NOW.date())]
    assert {row["reason"] for row in decisions} >= {
        "before_activation", "paper_entry_recorded", "higher_ranked_candidate_selected",
    }
    assert len([row for row in decisions if row["status"] == "accepted"]) == 1
    position = service.snapshot(database, owner)["position"]
    assert Decimal(position["entry"]) > Decimal(position["observed_price"]) > ref
    assert Decimal(position["risk"]) <= 100
    assert Decimal(position["entry_fee"]) > 0
    assert service.cycle(engine, provider, now=NOW, activated_at=NOW,
                         telegram=True) == "exit_quote_stale_or_unverified"
    completed = due + service.MONITOR_STEP
    exit_close = {"target": position["target"], "stop_loss": position["stop"],
                  "session_close": position["observed_price"]}[scenario]
    end = windows(NOW.date())[-1][1]
    if scenario == "session_close":
        completed = end - service.MONITOR_STEP
    provider.quote.return_value = None
    provider.quote.side_effect = lambda key: exit_quote(completed, exit_close).model_copy(
        update={"instrument_key": key})
    assert service.cycle(engine, provider, now=completed, activated_at=NOW,
                         telegram=True) == "exited"
    assert service.cycle(engine, provider, now=end, telegram=True) == "closed"
    ledger = service.snapshot(database, owner)
    assert ledger["entries"] == 1 and ledger["position"] is None
    trade = ledger["trades"][0]
    assert trade["exit_reason"] == scenario
    qty = trade["qty"]
    expected = (Decimal(trade["exit"]) * qty - Decimal(trade["exit_fee"])
                - Decimal(trade["entry"]) * qty - Decimal(trade["entry_fee"]))
    assert Decimal(ledger["daily_pnl"]) == expected
    assert Decimal(ledger["cash"]) == 10000 + expected
    assert Decimal(ledger["trades"][0]["exit_fee"]) > 0
    alerts = list(database.scalars(select(TelegramDelivery.message).where(
        TelegramDelivery.kind == "stock_equity",
    )))
    assert any("15-minute equity portfolio update" in alert for alert in alerts)
    assert any("BUY" in alert for alert in alerts)
    assert any("SELL" in alert and "P&L" in alert for alert in alerts)
    assert any(f"Session close · daily P&L ₹{ledger['daily_pnl']} · 1 entries" in alert
               for alert in alerts)


def test_local_opt_in_and_external_agent_are_isolated(database, monkeypatch):
    monkeypatch.delenv("TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES", raising=False)
    assert not LocalSettings().local_equity_auto_entries
    monkeypatch.setenv("TRADEPILOT_LOCAL_EQUITY_AUTO_ENTRIES", "true")
    assert LocalSettings().local_equity_auto_entries
    owner = database.scalar(select(User.id))
    database.add(AgentState(user_id=owner, mode="running", config={}, runtime={}))
    database.commit()
    with pytest.raises(ValueError, match="another execution mode"):
        service.initialize_agent(database, owner, NOW)
    database.rollback()
    assert database.get(AgentState, owner).mode == "running"


@pytest.mark.parametrize("enabled", [False, True])
def test_worker_records_effective_startup_state(migrated_db, database, monkeypatch, enabled):
    import sys

    settings, engine, _ = migrated_db
    configured = LocalSettings(
        postgres_password=settings.postgres_password, environment="development",
        runtime_mode="local", postgres_host="127.0.0.1",
        postgres_database=local.LOCAL_DATABASE, market_provider="upstox",
        upstox_analytics_token="fixture-token", local_equity_auto_entries=enabled,
    )
    worker = Mock()

    async def run(*args):
        worker(*args)

    monkeypatch.setattr(sys, "argv", ["equity.local"])
    monkeypatch.setattr(local, "LocalSettings", lambda: configured)
    monkeypatch.setattr(local, "build_engine", lambda _: engine)
    monkeypatch.setattr(local, "run", run)
    assert local.main() == 0
    owner = database.scalar(select(User.id))
    startup = database.scalars(service.records(owner, "eq-paper-startup")).one()
    assert startup.payload["automatic_entries"] is enabled
    assert startup.payload["activated_at"] == (startup.key if enabled else None)
    assert worker.call_args.args[-1] == (
        local.datetime.fromisoformat(startup.key) if enabled else None
    )
    assert (database.get(AgentState, owner) is not None) is enabled


def test_auto_entry_startup_queues_paper_only_telegram_confirmation(
    migrated_db, database, monkeypatch,
):
    import sys

    settings, engine, _ = migrated_db
    configured = LocalSettings(
        postgres_password=settings.postgres_password, environment="development",
        runtime_mode="local", postgres_host="127.0.0.1",
        postgres_database=local.LOCAL_DATABASE, market_provider="upstox",
        upstox_analytics_token="fixture-token", local_equity_auto_entries=True,
        telegram_enabled=True, telegram_bot_token="123456:fixture-token",
        telegram_chat_id="123456789",
    )
    monkeypatch.setattr(sys, "argv", ["equity.local", "--send-telegram"])
    monkeypatch.setattr(local, "LocalSettings", lambda: configured)
    monkeypatch.setattr(local, "build_engine", lambda _: engine)

    async def run(*_args):
        return None

    monkeypatch.setattr(local, "run", run)
    assert local.main() == 0
    owner = database.scalar(select(User.id))
    confirmation = database.scalar(select(TelegramDelivery).where(
        TelegramDelivery.user_id == owner,
        TelegramDelivery.kind == "stock_equity",
    ))
    assert confirmation and confirmation.status == "pending"
    assert "Automatic paper trading ENABLED" in confirmation.message
    assert "simulated BUY/SELL only" in confirmation.message
    assert "₹100/trade" in confirmation.message and "₹200" in confirmation.message
    assert "real broker orders" in confirmation.message


@pytest.mark.parametrize(("day", "cutoff"), [
    ("2026-12-02", "15:15"),
    ("2026-12-07", "15:30"),
])
def test_local_equity_preserves_continuous_close_and_early_close(day, cutoff):
    opening = datetime.fromisoformat(f"{day}T09:15:00+05:30")
    early = datetime.fromisoformat(f"{day}T13:00:00+05:30")
    end = datetime.fromisoformat(f"{day}T15:45:00+05:30")
    continuous = datetime.fromisoformat(f"{day}T{cutoff}:00+05:30")
    assert service.equity_windows([(opening, end)]) == [(opening, continuous)]
    assert service.equity_windows([(opening, early), (continuous, end)]) == [(opening, early)]


def test_december_2_square_off_precedes_auction(migrated_db, database, monkeypatch):
    _, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    opening = datetime.fromisoformat("2026-12-02T09:15:00+05:30")
    reported_end = opening + timedelta(hours=6, minutes=15)
    continuous_end = reported_end - STEP
    square_off = continuous_end - service.MONITOR_STEP
    due = continuous_end - 2 * STEP
    start = due + timedelta(seconds=2)
    scan_data = scanner()
    scan_data.key = due.astimezone(UTC).isoformat()
    signal = scan_data.payload["stocks"][0]["signal"]
    signal.update(timestamp=scan_data.key, expiry=(due + STEP).isoformat())
    monkeypatch.setattr(service, "last_scan", lambda *_: scan_data)
    provider = SimpleNamespace(
        session_windows=lambda *_: [(opening, reported_end)],
        quote=Mock(return_value=quote_at(due)),
        candle_intraday=Mock(),
    )
    service.initialize_agent(database, owner, opening)
    database.commit()

    assert service.cycle(engine, provider, now=start, activated_at=opening) == "entered"
    provider.quote.return_value = exit_quote(square_off, "100")
    assert service.cycle(engine, provider, now=square_off, activated_at=opening) == "exited"
    assert service.cycle(engine, provider, now=continuous_end, activated_at=opening) == "closed"
    assert service.cycle(engine, provider, now=reported_end, activated_at=opening) == "closed"
    ledger = service.snapshot(database, owner)
    assert ledger["position"] is None and ledger["entries"] == 1
    trade = ledger["trades"][0]
    assert trade["exit_reason"] == "session_close"
    assert datetime.fromisoformat(trade["exit_observed_at"]) == square_off
    assert provider.quote.call_count == 2
    provider.candle_intraday.assert_not_called()
