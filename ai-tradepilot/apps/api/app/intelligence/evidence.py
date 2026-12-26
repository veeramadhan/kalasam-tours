from datetime import UTC, timedelta
from decimal import Decimal
from hashlib import sha256
from json import dumps, loads

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.agent.service import record
from app.brokers.base import IST
from app.models import AgentRecord

SIGNAL = "ev-signal"
QUOTE = "ev-quote"
DECISION = "ev-decision"
BAR5 = "ev-bar5"
BAR15 = "ev-bar15"
REVISION = "ev-revision"
COLLECTION = "ev-collection"
SESSION = "ev-session"
REPORT = "ev-report"
RAW_KINDS = (SIGNAL, QUOTE, DECISION, BAR5, BAR15, REVISION, COLLECTION, SESSION)
STEP = timedelta(minutes=5)
VERSION = "nse-equity-rank-v1"


def key_for(instrument, stamp):
    return f"{stamp.astimezone(UTC).isoformat()}:{instrument}"


def daily(db, owner, kind, day):
    return db.scalars(select(AgentRecord).where(
        AgentRecord.user_id == owner, AgentRecord.kind == kind,
        AgentRecord.key >= day.isoformat(),
        AgentRecord.key < (day + timedelta(days=1)).isoformat(),
    ))


def append_many(db, owner, kind, payloads):
    if payloads:
        statement = insert(AgentRecord).values([
            dict(user_id=owner, kind=kind, key=key, payload=value)
            for key, value in payloads.items()
        ])
        db.execute(statement.on_conflict_do_nothing(index_elements=["user_id", "kind", "key"]))


def values(bar):
    return (bar.open, bar.high, bar.low, bar.close, bar.volume)


def capture_scanner_bars(db, owner, day, cached, results):
    originals, revisions = {}, {}
    for instrument, (bars, _, _) in results.items():
        previous = {bar.observed_at: bar for bar in cached.get(instrument, ())}
        for bar in bars:
            if bar.observed_at.astimezone(IST).date() != day:
                continue
            key = key_for(instrument, bar.observed_at)
            old = previous.get(bar.observed_at)
            if old is None:
                originals[key] = bar.model_dump(mode="json")
            elif values(old) != values(bar):
                originals[key] = old.model_dump(mode="json")
                digest = sha256(repr(values(bar)).encode()).hexdigest()[:20]
                revisions[f"{key}:{bar.received_at.isoformat()}:{digest}"] = bar.model_dump(
                    mode="json"
                )
    append_many(db, owner, BAR15, originals)
    append_many(db, owner, REVISION, revisions)


def capture_quote(db, owner, instrument, cutoff, quote, source, *, now):
    if not (
        quote.instrument_key == instrument and quote.observed_at is not None
        and cutoff < quote.observed_at <= quote.received_at <= now + timedelta(seconds=2)
        and timedelta(0) <= max(now, quote.received_at) - quote.observed_at
        <= timedelta(seconds=30)
        and max(now, quote.received_at) < cutoff + timedelta(minutes=2)
    ):
        return
    policy = {"execution": "execution", "scanner": "scan", "collector": "candidate"}[source]
    # Keep both sources so scanner evidence cannot be interpreted as the execution mark.
    record(db, owner, QUOTE, f"{key_for(instrument, cutoff)}:{policy}", {
        "source": source, **quote.model_dump(mode="json"), "depth": quote.depth,
        "depth_observed_at": (quote.depth_observed_at.isoformat()
                              if quote.depth_observed_at else None),
    })


def capture_signal(db, owner, row, scan, config, cutoff, now, close, candle, *,
                   continuous_end, emitted, inputs=None):
    signal = row["signal"]
    key = key_for(row["key"], cutoff)
    components = row["components"]
    market = Decimal(str(scan["benchmark_change_pct"])) if scan[
        "benchmark_change_pct"
    ] is not None else None
    regime = ("unverified" if market is None else "up" if market >= Decimal("0.1")
              else "down" if market <= Decimal("-0.1") else "range")
    record(db, owner, SIGNAL, key, {
        "instrument": row["key"], "symbol": row["symbol"], "sector": row["sector"],
        "cutoff": cutoff.isoformat(), "published_at": now.isoformat(),
        "research_session_end": close.isoformat(), "continuous_end": continuous_end.isoformat(),
        "regime": regime, "emitted": emitted,
        "benchmark_change_pct": str(market) if market is not None else None,
        "evidence": signal["evidence"], "components": components,
        "original_inputs": loads(dumps(inputs, default=str)) if inputs is not None else None,
        "strategy_version": VERSION, "strategy": signal["strategy"],
        "settings": config.model_dump(mode="json"), "universe": scan["universe"],
        "direction": signal["direction"], "score": signal["score"],
        "reference_price": signal["reference_price"], "entry_zone": signal["entry_zone"],
        "stop_loss": signal["stop_loss"], "target": signal["target"],
        "expiry": signal["expiry"], "candle": candle.model_dump(mode="json"),
        # Fixed shadow rule, evaluated against the original signal reference.
        "shadow": {
            "always_up_v1": "bullish",
            "candle_momentum_v1": (
                "bullish" if candle.close > candle.open else
                "bearish" if candle.close < candle.open else None
            ),
        },
    })


def decision(db, owner, instrument, cutoff, status, reason, now, *, position=None,
             attempt=False):
    key = key_for(instrument, cutoff)
    identity = f"{key}:{status}:{reason}"
    if attempt:
        identity += f":{now.astimezone(UTC).isoformat()}"
    record(db, owner, DECISION, identity, {
        "signal_key": key, "instrument": instrument, "status": status, "reason": reason,
        "observed_at": now.isoformat(), "position": position,
    })
