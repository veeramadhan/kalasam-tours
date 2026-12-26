from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text

from app.brokers.base import IST, ProviderError
from app.models import HistoricalBar, PaperLedger, ResearchJob, TradingAccount
from app.research.contracts import Backtest, Parameters, Window
from app.research.history import coverage, download, grid
from app.research.indicators import features
from app.research.jobs import ResearchWorker
from app.research.simulator import metrics, simulate
from tests.test_phase2 import login

D = Decimal
START = date(2025, 7, 1)
END = date(2025, 7, 21)
BASE = "/api/v1/research"


def config(**kwargs):
    values = dict(
        index="nifty",
        interval="15m",
        start=START,
        end=END,
        strategy="opening-range",
        parameters=Parameters(),
    )
    return Backtest(**(values | kwargs))


class History:
    source = "upstox"

    def __init__(self):
        self.calls = 0
        self.invalid = False
        self.gap = False
        self.limited = False

    def session_windows(self, now, exchange):
        assert exchange == "NSE"
        if now.weekday() > 4:
            return []
        return [(now.replace(hour=9, minute=15), now.replace(hour=15, minute=30))]

    def historical_window(self, key, interval, start, end):
        self.calls += 1
        if self.limited and self.calls == 1:
            raise ProviderError("rate_limited")
        rows = []
        day = start
        while day <= end:
            windows = [
                [at.isoformat() for at in pair]
                for pair in self.session_windows(
                    datetime.combine(day, datetime.min.time(), IST), "NSE"
                )
            ]
            for i, stamp in enumerate(grid(windows, interval)):
                price = D(25000) + D(i * 2) + (D(20) if i >= 5 else D(0))
                if self.gap and day == start and i == 3:
                    continue
                row = [stamp.isoformat(), price, price + 3, price - 3, price + 1, 0]
                rows.append(row)
                if self.gap and day == start and i == 2:
                    rows.append(row)
                if self.invalid and day == start and i == 4:
                    rows.append([stamp.isoformat(), 10, 5, 12, 11, 0])
            day += timedelta(days=1)
        return list(reversed(rows)), datetime.now(UTC)


@pytest.fixture
def history_db(database, migrated_db):
    _, engine, _ = migrated_db
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE historical_bars, history_coverage, research_sessions"))
    return engine


def test_sync_retry_duplicate_missing_resume_and_idempotency(history_db, database):
    source = History()
    source.gap = source.limited = True
    waits = []
    window = Window(index="nifty", interval="1h", start=START, end=START)
    download(history_db, source, window, lambda *_: None, wait=waits.append)
    report = coverage(database, window)[START]
    assert (report.status, report.expected, report.missing, report.duplicates) == (
        "incomplete",
        7,
        1,
        1,
    )
    assert waits[:2] == [1, 1]
    source.gap = False
    download(history_db, source, window, lambda *_: None, wait=lambda _: None)
    database.expire_all()
    assert coverage(database, window)[START].status == "complete"
    calls = source.calls
    download(history_db, source, window, lambda *_: None)
    assert source.calls == calls
    assert database.scalar(select(func.count()).select_from(HistoricalBar)) == 7


def test_validation_excludes_invalid_day(history_db, database):
    source = History()
    source.invalid = True
    window = Window(index="nifty", interval="15m", start=START, end=START)
    download(history_db, source, window, lambda *_: None, wait=lambda _: None)
    assert coverage(database, window)[START].invalid == 1
    assert coverage(database, window)[START].status == "warning"


def bars(values):
    start = datetime(2025, 7, 1, 9, 15, tzinfo=IST)
    return [
        SimpleNamespace(
            observed_at=start + timedelta(minutes=i * 5),
            open=D(v),
            high=D(v) + 1,
            low=D(v) - 1,
            close=D(v),
            volume=100,
        )
        for i, v in enumerate(values)
    ]


def test_indicator_accuracy_warmup_and_prefix_invariance():
    data = bars(list(range(1, 211)))
    session = list(features([(START, data)], 2))[0][2]
    assert session[7]["ema"][9] is None
    assert session[8]["ema"][9] == 5
    assert session[19]["sma"] == D("10.5")
    assert session[14]["rsi"] == 100
    assert session[13]["atr"] == 2
    assert session[199]["ema"][200] == D("100.5")
    assert session[25]["macd"] == 7
    assert session[33]["macd_histogram"] == 0
    assert session[0]["opening_high"] is None
    assert session[1]["opening_high"] == 3
    assert session[1]["vwap"] == D("1.5")
    assert session[20]["resistance"] == 21
    prefix = list(features([(START, data[:40])], 2))[0][2]
    assert prefix == session[:40]
    following = list(features([(START, data), (START + timedelta(days=1), data[:3])], 2))
    assert following[1][2][0]["previous_day_high"] == 211


def trading_session(values):
    data = bars(values)
    template = {"atr": D(2), "ema": {50: None}}
    return [(START, data, [template] * len(data))]


def test_next_bar_fill_conservative_stop_and_no_lookahead(monkeypatch):
    monkeypatch.setattr(
        "app.research.simulator.signal", lambda bar_name, bar, *_: (bar.close == 100, False)
    )
    session = trading_session([99, 100, 105, 107, 108])
    entry = session[0][1][2]
    entry.low, entry.high = D(99), D(115)
    result = simulate(session, config(slippage_bps=10, charges_bps=10), lambda: None)
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    assert trade["entry_at"] == entry.observed_at.isoformat()
    assert trade["entry_price"] == D("105.105")
    assert trade["reason"] == "stop"
    assert trade["exit_price"] < D("103.105")
    assert trade["charges"] > 0
    assert trade["net"] == result["net_pnl"] == trade["gross"] - trade["charges"]


def test_day_close_buying_power_and_entry_limits(monkeypatch):
    monkeypatch.setattr("app.research.simulator.signal", lambda *_: (True, False))
    actual = config(parameters=Parameters(target_r=None), slippage_bps=0, charges_bps=0)
    result = simulate(trading_session([100] * 7), actual, lambda: None)
    assert result["trades"][0]["reason"] == "session_close"
    high_slip = simulate(
        trading_session([100] * 7),
        config(capital=D(1), trade_risk=D(1), daily_loss=D(1), brokerage=D(1)),
        lambda: None,
    )
    assert high_slip["risk_rejections"]["buying_power"] > 0
    limit = simulate(
        trading_session([100] * 10),
        config(max_entries=1, parameters=Parameters(stop_atr=D(".25"), target_r=D(".5"))),
        lambda: None,
    )
    assert limit["total_trades"] == 1 and limit["risk_rejections"]["daily_entries"] > 0


def test_daily_loss_gap_blocks_more_entries(monkeypatch):
    monkeypatch.setattr("app.research.simulator.signal", lambda *_: (True, False))
    result = simulate(
        trading_session([100, 100, 100, 20, 20, 20, 20]),
        config(daily_loss=D(100), slippage_bps=0, charges_bps=0),
        lambda: None,
    )
    assert result["trades"][0]["reason"] == "stop_gap"
    assert result["risk_rejections"]["daily_loss"] > 0


def test_metrics_edge_cases():
    rows = [
        {"net": D(10), "gross": D(11), "charges": D(1)},
        {"net": D(-5), "gross": D(-4), "charges": D(1)},
    ]
    result = metrics(D(100), D(105), rows, [{"day": "2025-07-01", "equity": D(105)}], D(5))
    assert result["profit_factor"] == D(2)
    assert result["charges"] == D(2) and result["return"] == D(".05")
    assert result["sharpe"] is None and result["sortino"] is None
    assert result["monthly"][0]["return"] == D(".05")
    assert metrics(D(100), D(100), [], [], D(0))["win_rate"] is None


def auth(api):
    client, settings = api
    return client, {
        "Origin": settings.frontend_origin,
        "X-CSRF-Token": login(client, settings).json()["csrf_token"],
    }


def test_research_api_worker_reproducibility_isolation_and_options_gate(api, database, history_db):
    client, _ = api
    assert client.get(f"{BASE}/jobs").status_code == 401
    client, headers = auth(api)
    assert (
        client.post(f"{BASE}/backtests", json=config().model_dump(mode="json")).status_code == 403
    )
    blocked = client.post(
        f"{BASE}/backtests", headers=headers, json=config(mode="options").model_dump(mode="json")
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "option_history_unavailable"
    blocked = client.post(
        f"{BASE}/backtests", headers=headers, json=config(strategy="vwap").model_dump(mode="json")
    )
    assert blocked.json()["error"]["code"] == "volume_unavailable"
    assert len(client.get(f"{BASE}/strategies").json()) == 5
    assert (
        client.put(
            f"{BASE}/strategies/ema",
            headers=headers,
            json={
                "stop_atr": "1.5",
                "opening_bars": 2,
                "rsi_threshold": 35,
                "target_r": None,
            },
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{BASE}/coverage",
            params={
                "index": "nifty",
                "interval": "15m",
                "start": "2025-07-02",
                "end": "2025-07-01",
            },
        ).status_code
        == 422
    )
    provider = History()
    client.app.state.market.provider = provider
    params = Window(index="nifty", interval="15m", start=START, end=END).model_dump(mode="json")
    sync = client.post(f"{BASE}/sync", headers=headers, json=params)
    assert sync.status_code == 202, sync.text
    id_ = sync.json()["id"]
    worker = ResearchWorker(history_db, provider)
    assert worker.run_once()
    assert client.get(f"{BASE}/jobs/{id_}").json()["status"] == "completed"
    response = client.get(f"{BASE}/coverage", params=params)
    assert response.json()["complete_days"] == 15

    outcomes = []
    for _ in range(2):
        created = client.post(
            f"{BASE}/backtests", headers=headers, json=config().model_dump(mode="json")
        )
        assert created.status_code == 202, created.text
        id_ = created.json()["id"]
        assert worker.run_once()
        state = client.get(f"{BASE}/jobs/{id_}").json()
        assert state["status"] == "completed", state
        result = client.get(f"{BASE}/backtests/{id_}/results")
        assert result.status_code == 200, result.text
        outcomes.append(result.json())
        assert client.get(f"{BASE}/backtests/{id_}/trades").status_code == 200
        assert client.get(f"{BASE}/backtests/{id_}/equity").status_code == 200
        assert client.get(f"{BASE}/backtests/{id_}/comparison").status_code == 200
        assert "sequence,day,entry_at" in client.get(f"{BASE}/backtests/{id_}/export.csv").text
    assert outcomes[0] == outcomes[1]
    assert len(outcomes[0]["data_fingerprint"]) == 64
    assert outcomes[0]["segments"][1]["end"] < outcomes[0]["segments"][2]["start"]
    assert all(
        row["end"] < outcomes[0]["segments"][2]["start"] for row in outcomes[0]["walk_forward"]
    )
    assert database.scalar(select(TradingAccount.cash_balance)) == D(10000)
    assert database.scalar(select(func.count()).select_from(PaperLedger)) == 1


def test_queue_bound_dedup_cancel_and_restart(api, database, history_db):
    client, headers = auth(api)
    jobs = []
    for n in range(4):
        payload = config(capital=D(10000 + n)).model_dump(mode="json")
        job = client.post(f"{BASE}/backtests", headers=headers, json=payload).json()
        jobs.append(job["id"])
        assert (
            client.post(f"{BASE}/backtests", headers=headers, json=payload).json()["id"]
            == job["id"]
        )
    limit = client.post(
        f"{BASE}/backtests", headers=headers, json=config(capital=D(10005)).model_dump(mode="json")
    )
    assert limit.status_code == 429
    ended = client.post(f"{BASE}/jobs/{jobs[0]}/cancel", headers=headers).json()
    assert ended["status"] == "cancelled"
    database.execute(
        text("UPDATE research_jobs SET status = 'running' WHERE id = :id"), {"id": jobs[1]}
    )
    database.commit()
    worker = ResearchWorker(history_db, History())
    assert worker.run_once()
    result = client.get(f"{BASE}/jobs/{jobs[1]}").json()
    assert result["status"] == "failed" and result["error"].startswith("insufficient_history")
    assert database.scalar(select(func.count()).select_from(ResearchJob)) == 4


def test_running_cancel_discards_result(api, database, history_db, monkeypatch):
    client, headers = auth(api)
    job = client.post(
        f"{BASE}/backtests", headers=headers, json=config().model_dump(mode="json")
    ).json()

    def attempt_result(_engine, _config, checkpoint):
        checkpoint(10)
        response = client.post(f"{BASE}/jobs/{job['id']}/cancel", headers=headers)
        assert response.json()["status"] == "running" and response.json()["cancel_requested"]
        checkpoint(11)
        pytest.fail("A cancelled evaluation passed its checkpoint")

    monkeypatch.setattr("app.research.jobs.evaluate", attempt_result)
    assert ResearchWorker(history_db, History()).run_once()
    assert client.get(f"{BASE}/jobs/{job['id']}").json()["status"] == "cancelled"
    assert client.get(f"{BASE}/backtests/{job['id']}/results").status_code == 409
    assert database.scalar(select(TradingAccount.cash_balance)) == D(10000)
