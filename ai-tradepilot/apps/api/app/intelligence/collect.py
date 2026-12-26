from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from resource import RUSAGE_SELF, getrusage
from time import monotonic

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.agent.service import record, records
from app.brokers.base import IST, ProviderError
from app.brokers.upstox.provider import UpstoxProvider
from app.cloud.storage import usage
from app.equity.service import state
from app.intelligence.evaluate import build_report
from app.intelligence.evidence import (
    BAR5,
    COLLECTION,
    DECISION,
    QUOTE,
    RAW_KINDS,
    REPORT,
    SESSION,
    SIGNAL,
    STEP,
    append_many,
    capture_quote,
    daily,
    decision,
    key_for,
)
from app.market_data.candles import completed_slots
from app.models import AgentRecord, User
from app.scanner.service import Pacer
from app.telegram.outbox import enqueue

LOCK = 870121
REPORT_DELAY = timedelta(minutes=5)
RAW_DAYS = 30
REPORT_DAYS = 365


def expire_undecided(db, owner, day, now):
    decided = {row.payload["signal_key"] for row in daily(db, owner, DECISION, day)}
    for row in daily(db, owner, SIGNAL, day):
        signal = row.payload
        cutoff = datetime.fromisoformat(signal["cutoff"])
        if row.key not in decided and now >= min(
            datetime.fromisoformat(signal["expiry"]), cutoff + timedelta(minutes=2)
        ):
            decision(db, owner, signal["instrument"], cutoff, "expired",
                     "execution_window_elapsed_without_decision", now)


def fresh_quotes(db, owner, provider, day, signals, now):
    candidates = {}
    for signal in signals:
        cutoff = datetime.fromisoformat(signal["cutoff"])
        key = signal["instrument"]
        if cutoff <= now < cutoff + timedelta(minutes=2):
            candidates[key] = cutoff
    if not candidates:
        return
    seen = {row.key.rsplit(":", 1)[0] for row in daily(db, owner, QUOTE, day)
            if not row.key.endswith(":scan")}
    candidates = {key: cutoff for key, cutoff in candidates.items()
                  if key_for(key, cutoff) not in seen}
    if not candidates:
        return
    try:
        raw, received = provider.client.api(
            "/v3/market-quote/quotes", params={"instrument_key": ",".join(sorted(candidates))},
        )
    except ProviderError:
        return
    if not isinstance(raw, dict):
        return
    for item in raw.values():
        if not isinstance(item, dict):
            continue
        key = item.get("instrument_token")
        if not isinstance(key, str) or key not in candidates:
            continue
        try:
            quote = UpstoxProvider.quote_item(key, item, received)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        capture_quote(db, owner, key, candidates[key], quote, "collector", now=received)


def finish(db, owner, day, now, telegram):
    portfolio = state(db, owner)
    same_day = portfolio["day"] == day.isoformat()
    ledger = {"realized_pnl": portfolio["daily_pnl"] if same_day else None,
              "entries": portfolio["entries"] if same_day else None,
              "exit_unresolved": bool(portfolio.get("unresolved"))}
    report = build_report(db, owner, day, ledger)
    if not record(db, owner, REPORT, day.isoformat(), report):
        return
    if telegram:
        lines = [f"NSE strategy intelligence · {day} · research and paper",
                 f"Signals {report['signals']} · quotes {report['first_quotes']} "
                 f"· with depth {report['quotes_with_depth']}",
                 (f"Paper entries {ledger['entries']} · realized P&L ₹{ledger['realized_pnl']}"
                  if same_day else "Paper ledger unavailable for this session")]
        if ledger["exit_unresolved"]:
            lines.append("Paper exit unresolved")
        lines.extend(
            f"{row['horizon']}m direction {row['correct']}/{row['scored']}"
            for row in report["accuracy"] if row["dimension"] == "all"
        )
        for row in report["accuracy"]:
            if row["dimension"] == "score_band" and row["horizon"] == 15:
                lines.append(f"Score {row['group']} · {row['correct']}/{row['scored']} at 15m")
        for row in report["shadow"]:
            if row["horizon"] == 15:
                lines.append(f"{row['strategy']} · {row['shadow']['correct']}/"
                             f"{row['shadow']['scored']} at 15m")
        lines.extend(f"{status} {count}" for status, count in sorted(report["decisions"].items()))
        top = sorted(report["reasons"].items(), key=lambda item: (-item[1], item[0]))[:4]
        lines.extend(f"{reason} · {count}" for reason, count in top)
        enqueue(db, owner, f"intelligence-close:{day}", "stock_report", "\n".join(lines), now,
                expires=now + timedelta(hours=2))
    for kinds, days in ((RAW_KINDS, RAW_DAYS), ((REPORT,), REPORT_DAYS)):
        db.execute(delete(AgentRecord).where(
            AgentRecord.user_id == owner, AgentRecord.kind.in_(kinds),
            AgentRecord.key < (day - timedelta(days=days)).isoformat(),
        ))


def collect(engine, provider, *, now, telegram=False):
    started = monotonic()
    day = now.astimezone(IST).date()
    day_key = day.isoformat()
    with Session(engine) as db, db.begin():
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:lock)"), {"lock": LOCK}):
            return {"status": "busy"}
        owners = list(db.scalars(select(User.id).limit(2)))
        if len(owners) != 1:
            return {"status": "owner_unverified"}
        owner = owners[0]
        if db.scalar(records(owner, REPORT).where(AgentRecord.key == day_key)):
            return {"status": "already_reported"}
        signals = [row.payload for row in daily(db, owner, SIGNAL, day)]
        session = db.scalar(records(owner, SESSION).where(AgentRecord.key == day_key))
        if not signals and session is None:
            return {"status": "waiting"}
        expire_undecided(db, owner, day, now)
        if session:
            closing = max(datetime.fromisoformat(end)
                          for _, end in session.payload["exchange_windows"])
        else:
            closing = max(datetime.fromisoformat(s["research_session_end"]) for s in signals)
        final = now >= closing + REPORT_DELAY
        if not usage(db)["optional_capture_allowed"]:
            if final:
                finish(db, owner, day, now, telegram)
            return {"status": "evidence_storage_limit"}
        fresh_quotes(db, owner, provider, day, signals, now)
        try:
            windows = provider.session_windows(now, "NSE")
        except ProviderError as error:
            if final:
                finish(db, owner, day, now, telegram)
            return {"status": error.code}
        grid = completed_slots(windows, STEP, day, now)
        latest = max(grid.values(), default=None)
        if not latest:
            return {"status": "waiting"}
        tick = f"{latest.astimezone(UTC).isoformat()}{':final' if final else ''}"
        if not record(db, owner, COLLECTION, tick, {"at": now.isoformat()}):
            return {"status": "already_collected"}
        ranges = {}
        for signal in signals:
            start = datetime.fromisoformat(signal["cutoff"])
            end = min(start + timedelta(hours=1), datetime.fromisoformat(signal["continuous_end"]))
            if start < end and (final or start < latest <= end + STEP):
                ranges.setdefault(signal["instrument"], []).append((start, end))

        def fetch(key):
            try:
                return key, pacer.call(provider.candle_intraday, key, "5m", day, latest), None
            except ProviderError as error:
                return key, [], error.code

        pacer = Pacer(2, monotonic() + 50)
        received, errors = {}, {}
        with ThreadPoolExecutor(max_workers=3) as workers:
            for key, bars, error in workers.map(fetch, sorted(ranges)):
                if error:
                    errors[error] = errors.get(error, 0) + 1
                for bar in bars:
                    end = grid.get(bar.observed_at)
                    if (end is not None and end <= bar.received_at
                            and bar.volume is not None and bar.volume > 0
                            and any(start <= bar.observed_at and end <= stop
                                    for start, stop in ranges[key])):
                        received[key_for(key, bar.observed_at)] = bar.model_dump(mode="json")
        append_many(db, owner, BAR5, received)
        if final:
            finish(db, owner, day, now, telegram)
        return {"status": "reported" if final else "collected",
                "instruments": len(ranges), "valid_observations": len(received), "errors": errors,
                "elapsed_seconds": round(monotonic() - started, 3),
                "worker_peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss}
