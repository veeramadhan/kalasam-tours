from datetime import UTC, datetime, timedelta
from decimal import Decimal
from resource import RUSAGE_SELF, getrusage
from types import SimpleNamespace

from sqlalchemy import func, select

from app.agent.service import record
from app.brokers.base import Candle
from app.brokers.upstox.provider import UpstoxProvider
from app.intelligence import evidence
from app.intelligence.collect import collect
from app.intelligence.validation import chronological
from app.models import AgentRecord, TelegramDelivery, User
from app.scanner.universe import ScannerConfiguration
from tests.conftest import PASSWORD, USERNAME

KEY = "NSE_EQ|INE000000001"
START = datetime(2026, 12, 2, 3, 45, tzinfo=UTC)
CUTOFF = START + timedelta(minutes=15)
END = START + timedelta(hours=6)
DAY = START.date()


def candle(stamp, close="100", *, minute=5):
    price = Decimal(close)
    return Candle(observed_at=stamp, received_at=stamp + timedelta(minutes=minute, seconds=1),
                  open=price, high=price + 1, low=price - 1, close=price, volume=3000)


def signal(db, owner, instrument=KEY):
    original = candle(START, minute=15)
    row = {"key": instrument, "symbol": instrument[-3:], "sector": "Financial Services",
           "components": {"trend": 25}, "signal": {
        "reference_price": "100", "entry_zone": [99.5, 100.5], "stop_loss": 98,
        "target": 103, "evidence": {"rsi": 61}, "score": 93, "direction": "bullish",
        "strategy": "ema-trend", "expiry": (CUTOFF + timedelta(minutes=15)).isoformat(),
    }}
    evidence.capture_signal(
        db, owner, row, {"benchmark_change_pct": ".14", "universe": "nifty50"},
        ScannerConfiguration(), CUTOFF, CUTOFF + timedelta(seconds=2), END, original,
        continuous_end=END, emitted=True,
    )


def depth_item(stamp):
    return {
        "instrument_token": KEY, "timestamp": stamp.isoformat(), "last_price": "100.05",
        "last_trade_time": int(stamp.timestamp() * 1000),
        "depth": {"buy": [{"price": "100", "quantity": 10}],
                  "sell": [{"price": "100.10", "quantity": 10}]},
    }


def test_original_observations_survive_provider_revisions(database):
    owner = database.scalar(select(User.id))
    original = candle(START, minute=15)
    later = candle(START, "101", minute=20)
    evidence.capture_scanner_bars(database, owner, DAY, {}, {KEY: ([original], "ready", None)})
    evidence.capture_scanner_bars(
        database, owner, DAY, {KEY: [original]}, {KEY: ([later], "ready", None)},
    )
    evidence.capture_scanner_bars(
        database, owner, DAY, {KEY: [original]}, {KEY: ([later], "ready", None)},
    )
    first = list(evidence.daily(database, owner, evidence.BAR15, DAY))
    revisions = list(evidence.daily(database, owner, evidence.REVISION, DAY))
    assert [r.payload["close"] for r in first] == ["100"]
    assert [r.payload["close"] for r in revisions] == ["101"]
    assert first[0].payload["received_at"] != revisions[0].payload["received_at"]


def test_forward_collection_report_and_telegram_are_idempotent(migrated_db, database):
    _, engine, _ = migrated_db
    owner = database.scalar(select(User.id))
    signal(database, owner)
    signal(database, owner, "NSE_EQ|INE000000002")
    expired_raw_day = DAY - timedelta(days=31)
    expired_report_day = DAY - timedelta(days=366)
    record(database, owner, evidence.BAR5, expired_raw_day.isoformat(), {})
    record(database, owner, evidence.REPORT, expired_report_day.isoformat(), {})
    stamp = CUTOFF + timedelta(seconds=10)
    quote = UpstoxProvider.quote_item(KEY, depth_item(stamp), stamp)
    evidence.capture_quote(database, owner, KEY, CUTOFF, quote, "collector", now=stamp)
    evidence.capture_quote(database, owner, KEY, CUTOFF, quote, "collector", now=stamp)
    evidence.decision(database, owner, KEY, CUTOFF, "skipped", "automatic_entries_inactive", stamp)
    database.commit()
    bars = [candle(CUTOFF + i*evidence.STEP, "101" if i == 0 else "103") for i in range(12)]
    provider = SimpleNamespace(
        session_windows=lambda *_: [(START, END)],
        candle_intraday=lambda key, *_: bars if key == KEY else [],
    )
    collected = collect(engine, provider, now=CUTOFF + evidence.STEP + timedelta(seconds=2))
    assert collected["status"] == "collected"
    bars[0] = candle(CUTOFF, "102")
    after = END + timedelta(minutes=6)
    assert collect(engine, provider, now=after, telegram=True)["status"] == "reported"
    assert collect(engine, provider, now=after, telegram=True)["status"] == "already_reported"
    report = next(evidence.daily(database, owner, evidence.REPORT, DAY)).payload
    assert report["first_quotes"] == report["quotes_with_depth"] == 1
    assert report["quotes_with_verified_depth"] == 1
    assert not list(evidence.daily(database, owner, evidence.BAR5, expired_raw_day))
    assert not list(evidence.daily(database, owner, evidence.REPORT, expired_report_day))
    assert report["decisions"] == {"skipped": 1, "expired": 1}
    assert report["outcomes"]["5:missing_observation"] == 1
    outcomes = report["signal_outcomes"]
    assert outcomes[f"{evidence.key_for(KEY, CUTOFF)}:5"]["close"] == "101"
    assert outcomes[f"{evidence.key_for(KEY, CUTOFF)}:60"]["level_outcome"] == "target"
    assert outcomes[f"{evidence.key_for(KEY, CUTOFF)}:60"]["mfe_pct"] == 4
    assert report["expectancy"][0]["observations"] == 1
    deliveries = list(database.scalars(select(TelegramDelivery)))
    assert len(deliveries) == 1 and "5m direction 1/1" in deliveries[0].message


def test_report_api_is_private_and_chronological(api, database):
    client, settings = api
    assert client.get("/api/v1/strategy-intelligence").status_code == 401
    owner = database.scalar(select(User.id))
    signal(database, owner)
    for day in ["2026-11-30", "2026-11-27", "2026-11-26"]:
        report = {"day": day, "shadow": [], "signal_outcomes": {"key:15": {"close": "100"}}}
        record(database, owner, evidence.REPORT, day, report)
    database.commit()
    login = client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD},
        headers={"Origin": settings.frontend_origin},
    )
    assert login.status_code == 200
    report = client.get("/api/v1/strategy-intelligence?day=2026-11-30").json()
    assert report["report"] == {"day": "2026-11-30", "shadow": [], "finalized": True}
    splits = report["validation"]["splits"]
    assert [part["name"] for part in splits] == ["development", "validation", "out_of_sample"]
    assert splits[0]["end"] < splits[1]["start"] < splits[2]["start"]
    result = client.get("/api/v1/strategy-intelligence/outcomes?day=2026-11-30").json()
    assert result["outcomes"] == {"key:15": {"close": "100"}}
    evidence_response = client.get("/api/v1/strategy-intelligence/evidence", params={
        "instrument": KEY, "cutoff": CUTOFF.isoformat(),
    }).json()
    assert evidence_response["signal"]["reference_price"] == "100"
    assert chronological([{"day": "2026-11-30"}])["status"] == "insufficient_sessions"


def test_storage_profile_for_full_session(database):
    owner = database.scalar(select(User.id))
    payloads = {}
    for i in range(50):
        instrument = f"NSE_EQ|INE{i:09d}"
        for slot in range(72):
            bar = candle(START + slot*evidence.STEP, str(100+i+Decimal(slot)/100))
            payloads[evidence.key_for(instrument, bar.observed_at)] = bar.model_dump(mode="json")
    evidence.append_many(database, owner, evidence.BAR5, payloads)
    size = database.scalar(select(func.sum(func.pg_column_size(AgentRecord.payload))).where(
        AgentRecord.kind == evidence.BAR5,
    ))
    assert size < 1_500_000
    print(f"STRATEGY EVIDENCE rows={len(payloads)} payload_bytes={size} "
          f"fixture_peak_rss_kib={getrusage(RUSAGE_SELF).ru_maxrss}")
