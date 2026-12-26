from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from resource import RUSAGE_SELF, getrusage
from statistics import median
from threading import Lock
from time import monotonic, sleep

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.agent.service import record, records
from app.brokers.base import INDEX_KEYS, IST, Candle, ProviderError
from app.cloud.storage import usage
from app.intelligence import evidence as archive
from app.market_data.candles import completed_slots
from app.models import AgentRecord, AgentState, ResearchSession, User
from app.scanner.analysis import measure, rank
from app.scanner.universe import INDEX_SIZES, ScannerConfiguration, constituents, discover
from app.telegram.outbox import enqueue

STEP = timedelta(minutes=15)
HISTORY = 220
BENCHMARK = INDEX_KEYS["nifty"]
SCAN_LOCK = 870119


def put_many(db, owner, kind, payloads):
    if not payloads:
        return
    row = insert(AgentRecord).values([
        {"user_id": owner, "kind": kind, "key": key, "payload": payload}
        for key, payload in payloads.items()
    ])
    db.execute(row.on_conflict_do_update(
        index_elements=["user_id", "kind", "key"], set_={"payload": row.excluded.payload},
    ))


def put(db, owner, kind, key, payload):
    put_many(db, owner, kind, {key: payload})


def load(db, owner, kind, key):
    return db.scalar(records(owner, kind).where(AgentRecord.key == key))


def configuration(db, owner):
    row = load(db, owner, "stock-config", "settings")
    return ScannerConfiguration.model_validate(row.payload if row else {})


def last_scan(db, owner):
    return db.scalar(records(owner, "stock-scan").order_by(AgentRecord.key.desc()).limit(1))


class Pacer:
    def __init__(self, rate, deadline):
        self.rate, self.deadline = rate, deadline
        self.started = self.next = monotonic()
        self.lock = Lock()

    def call(self, function, *args, **kwargs):
        with self.lock:
            now = monotonic()
            start = max(now, self.next)
            if start + 2 >= self.deadline:
                raise ProviderError("scan_time_budget")
            self.next = start + 1 / self.rate
        sleep(max(0, start - now))
        return function(*args, **kwargs)


def spread_by_key(provider, keys, cutoff, now, pacer, observations=None):
    result = {}
    for offset in range(0, len(keys), 100):
        data, received = pacer.call(
            provider.client.api, "/v3/market-quote/quotes",
            params={"instrument_key": ",".join(keys[offset:offset + 100])},
        )
        if not isinstance(data, dict):
            raise ProviderError("malformed_response")
        for row in data.values():
            if observations is not None and isinstance(row, dict):
                key = row.get("instrument_token")
                if isinstance(key, str) and key in keys:
                    observations[key] = (row, received)
            try:
                key = row["instrument_token"]
                stamp = datetime.fromisoformat(row["timestamp"])
                depth = row["depth"]
                bids = [Decimal(str(item["price"])) for item in depth["buy"]
                        if item["quantity"] > 0]
                asks = [Decimal(str(item["price"])) for item in depth["sell"]
                        if item["quantity"] > 0]
                bid, ask = max(bids), min(asks)
                if cutoff <= stamp and now - timedelta(minutes=2) <= stamp <= (
                    now + timedelta(seconds=20)
                ) and 0 < bid <= ask:
                    result[key] = (ask - bid) * 20_000 / (ask + bid)
            except (AttributeError, KeyError, ValueError, TypeError, InvalidOperation):
                continue
    return result


def sync(provider, key, cached, grid, now, pacer):
    required = list(grid)[-200:]
    cutoff = grid[required[-1]]
    day = now.astimezone(IST).date()
    known = {bar.observed_at: bar for bar in cached if bar.observed_at in grid}

    def merge(rows):
        for bar in rows:
            end = grid.get(bar.observed_at)
            if end is not None and end <= bar.received_at:
                known[bar.observed_at] = bar

    error = None
    try:
        missing_prior = [
            stamp for stamp in required[:-1]
            if stamp not in known and stamp.astimezone(IST).date() < day
        ]
        if missing_prior:
            merge(pacer.call(
                provider.candle_history, key, "15m", missing_prior[0].astimezone(IST).date(),
                day - timedelta(days=1), None,
            ))
        if any(stamp not in known for stamp in required if stamp.astimezone(IST).date() == day):
            merge(pacer.call(provider.candle_intraday, key, "15m", day, cutoff))
    except ProviderError as failure:
        error = failure.code
    bars = [known[key] for key in sorted(known)[-HISTORY:]]
    if required[-1] not in known:
        return bars, "stale" if bars else "failed", error or "missing_completed_candle"
    if len(required) < 200 or any(stamp not in known for stamp in required):
        return bars, "insufficient_data", error or "incomplete_warmup"
    return bars, "ready", None


def calendar(db, provider, day, now, pacer):
    start = day - timedelta(days=17)
    stored = {
        row.day: row.windows for row in db.scalars(
            select(ResearchSession).where(ResearchSession.day.between(start, day))
        )
    }
    combined = {}
    for offset in range(18):
        date = start + timedelta(days=offset)
        if date in stored and date != day:
            windows = [
                tuple(datetime.fromisoformat(value) for value in pair) for pair in stored[date]
            ]
        else:
            windows = pacer.call(
                provider.session_windows, datetime.combine(date, time.min, IST), "NSE",
            )
            if date not in stored:
                db.execute(insert(ResearchSession).values(
                    day=date, windows=[[a.isoformat(), b.isoformat()] for a, b in windows],
                ).on_conflict_do_nothing())
        combined.update(completed_slots(windows, STEP, date, now))
    return dict(sorted(combined.items())[-HISTORY:])


def catalog(db, owner, provider, config, day, pacer):
    source = config.universe if config.universe in INDEX_SIZES else "nse"
    saved = load(db, owner, "stock-universe", source)
    if saved and saved.payload["day"] == day.isoformat():
        stocks = saved.payload["stocks"]
    else:
        try:
            members = pacer.call(constituents, source if source != "nse" else "nifty500")
        except ProviderError:
            if source != "nse":
                raise
            members = {}
        stocks = discover(
            pacer.call(provider.client.master), pacer.call(provider.client.master, suspended=True),
            members if source != "nse" else None,
        )
        if source == "nse":
            for stock in stocks:
                stock["sector"] = members.get(stock["key"].partition("|")[2])
        put(db, owner, "stock-universe", source, {"day": day.isoformat(), "stocks": stocks})
    if config.universe != "watchlist":
        return stocks, []
    chosen = [stock for stock in stocks if stock["symbol"] in config.watchlist]
    return chosen, sorted(set(config.watchlist) - {stock["symbol"] for stock in chosen})


def summary(scan):
    stamp = datetime.fromisoformat(scan["cutoff"]).astimezone(IST).strftime("%H:%M")
    lines = [
        f"NSE stock scanner · {stamp} IST",
        f"Coverage {scan['scanned']}/{scan['total']} · stale {scan['stale']}"
        f" · failed {scan['failed']}",
    ]
    for direction in ("bullish", "bearish"):
        picks = [
            f"{row['symbol']} {row['score']}" for row in scan["stocks"]
            if row["classification"] == direction and row["score"] >= scan["threshold"]
        ][:5]
        lines.append(f"{direction.title()} · {', '.join(picks) or 'None'}")
    sectors = [f"{name} {value:+.2f}%" for name, value in scan["sectors"].items()]
    if sectors:
        lines.append("Industry momentum · " + ", ".join(sectors[:6]))
    return "\n".join(lines)


def finalize(db, owner, scan, config, now, close, telegram, *, intelligence=None):
    cutoff = datetime.fromisoformat(scan["cutoff"])
    key = scan["cutoff"]
    previous = last_scan(db, owner)
    active = previous.payload.get("active_signals", {}) if previous else {}
    positions = {row["key"]: row for row in scan["stocks"]}
    invalidated = []
    continuing = {}
    for instrument, signal in active.items():
        row = positions.get(instrument) or {}
        evidence = row.get("evidence") or {}
        long = signal["direction"] == "bullish"
        stop_hit = bool(evidence) and (
            evidence["bar_low"] <= signal["stop_loss"] if long
            else evidence["bar_high"] >= signal["stop_loss"]
        )
        if now >= datetime.fromisoformat(signal["expiry"]):
            continue
        if stop_hit:
            invalidated.append(signal["symbol"])
        else:
            continuing[instrument] = signal
    new = []
    for row in scan["stocks"]:
        signal = row["signal"]
        if signal is None:
            continue
        identifier = f"{row['key']}:{key}"
        signal.update(
            symbol=row["symbol"], instrument_key=row["key"], timestamp=key, score=row["score"],
            evidence=row["evidence"],
            expiry=min(close, datetime.fromisoformat(key) + 3 * STEP).isoformat(),
        )
        previous_signal = active.get(row["key"])
        suppressed = previous_signal and cutoff < datetime.fromisoformat(previous_signal["expiry"])
        if intelligence is not None:
            candle, quote, continuous_end, published, late, inputs = intelligence[row["key"]]
            archive.capture_signal(
                db, owner, row, scan, config, cutoff, published, close, candle,
                continuous_end=continuous_end, emitted=not (suppressed or late), inputs=inputs,
            )
            if quote:
                archive.capture_quote(db, owner, row["key"], cutoff, quote, "scanner",
                                       now=quote.received_at)
            if late:
                archive.decision(db, owner, row["key"], cutoff, "expired",
                                  "scanner_publish_deadline_elapsed", published)
                row["signal"] = None
                continue
            if suppressed:
                archive.decision(db, owner, row["key"], cutoff, "skipped",
                                  "active_signal_suppression", published)
        if suppressed:
            row["signal"] = None
            continue
        continuing[row["key"]] = signal
        if record(db, owner, "stock-signal", identifier, signal) and row["score"] >= (
            config.alert_threshold
        ):
            new.append(f"{row['symbol']} {signal['direction']} {row['score']}")
    scan["active_signals"] = continuing
    if not record(db, owner, "stock-scan", key, scan) or not telegram:
        return
    if now < close:
        message = summary(scan)
        if new:
            message += "\nNew signals · " + ", ".join(new[:10])
        if invalidated:
            message += "\nInvalidated · " + ", ".join(invalidated[:10])
        if scan["quote_error"] or scan["stale"] or scan["failed"] or scan["benchmark_error"]:
            message += "\nScanner data degraded"
        enqueue(db, owner, f"stocks:{key}", "stock_summary", message, now,
                expires=cutoff + STEP)


def close_report(db, owner, day, close, now, telegram):
    latest = last_scan(db, owner)
    if now < close + timedelta(minutes=5) or latest is None:
        return
    scan = latest.payload
    if datetime.fromisoformat(scan["cutoff"]).astimezone(IST).date() != day:
        return
    watch = [row["symbol"] for row in scan["stocks"] if row["score"] >= scan["threshold"]][:10]
    report = {"day": day.isoformat(), "scan": scan["cutoff"], "watchlist": watch}
    if record(db, owner, "stock-report", day.isoformat(), report) and telegram:
        message = f"NSE stock research close · {day}\n{summary(scan)}"
        message += "\nNext-session watchlist · " + (", ".join(watch) or "None")
        enqueue(db, owner, f"stocks-close:{day}", "stock_report", message, now)


def scan(engine, provider, settings, *, now, telegram=False, budget=32, local_nifty50=False,
         capture_intelligence=False):
    started = monotonic()
    pacer = Pacer(settings.stock_scanner_rps, started + budget)
    day = now.astimezone(IST).date()
    with Session(engine) as db, db.begin():
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:lock)"), {"lock": SCAN_LOCK}):
            return {"status": "busy"}
        if local_nifty50:
            owners = list(db.scalars(select(User.id).limit(2)))
            owner = owners[0] if len(owners) == 1 else None
        else:
            owner = db.scalar(select(AgentState.user_id).where(AgentState.mode == "running"))
        if owner is None:
            return {"status": "inactive"}
        try:
            with db.begin_nested():
                result = run_scan(db, owner, provider, settings, pacer, now, day, telegram,
                                  local_nifty50=local_nifty50,
                                  capture_intelligence=capture_intelligence and local_nifty50)
        except ProviderError as error:
            result = {"status": error.code}
            if telegram:
                bucket = int(now.timestamp()) // 3600
                enqueue(db, owner, f"stock-health:{bucket}", "stock_health",
                        f"NSE stock scanner unavailable · {error.code}", now)
        result.update(heartbeat=now.isoformat(), elapsed_seconds=round(monotonic() - started, 3))
        if result["status"] != "waiting":
            put(db, owner, "stock-status", "latest", result)
        return result


def run_scan(db, owner, provider, settings, pacer, now, day, telegram, *, local_nifty50=False,
             capture_intelligence=False):
    windows = pacer.call(provider.session_windows, now, "NSE")
    today = completed_slots(windows, STEP, day, now)
    if not today:
        return {"status": "waiting"}
    cutoff, close = max(today.values()), max(end for _, end in windows)
    key = cutoff.astimezone(UTC).isoformat()
    previous = last_scan(db, owner)
    if previous and previous.key >= key:
        close_report(db, owner, day, close, now, telegram)
        return {"status": "already_scanned"}

    if not usage(db)["optional_capture_allowed"]:
        raise ProviderError("scanner_storage_limit")
    config = configuration(db, owner)
    if local_nifty50:
        config = config.model_copy(update={"universe": "nifty50"})
    stocks, unresolved = catalog(db, owner, provider, config, day, pacer)
    if not stocks or len(stocks) > settings.stock_scanner_max_symbols:
        raise ProviderError("universe_exceeds_pilot_limit" if stocks else "empty_stock_universe")
    if local_nifty50 and len(stocks) != INDEX_SIZES["nifty50"]:
        raise ProviderError("nifty50_universe_incomplete")
    grid = calendar(db, provider, day, now, pacer)
    if cutoff not in grid.values():
        raise ProviderError("calendar_changed")
    if capture_intelligence:
        record(db, owner, archive.SESSION, day.isoformat(), {
            "exchange_windows": [[start.isoformat(), end.isoformat()] for start, end in windows],
            "members": [{"key": stock["key"], "symbol": stock["symbol"],
                         "sector": stock["sector"]} for stock in stocks],
            "observed_at": now.isoformat(),
        })
    keys = [BENCHMARK, *(stock["key"] for stock in stocks)]
    cached = {
        row.key: [Candle.model_validate(bar) for bar in row.payload["bars"]]
        for row in db.scalars(records(owner, "stock-bars").where(AgentRecord.key.in_(keys)))
    }
    quote_error = None
    observations = {} if capture_intelligence else None
    try:
        spreads = spread_by_key(provider, keys[1:], cutoff, now, pacer, observations)
    except ProviderError as error:
        spreads, quote_error = {}, error.code

    if not spreads and quote_error is None:
        quote_error = "quote_depth_unverified"

    def fetch(instrument):
        return sync(provider, instrument, cached.get(instrument, []), grid, now, pacer)

    with ThreadPoolExecutor(max_workers=settings.stock_scanner_concurrency) as pool:
        results = dict(zip(keys, pool.map(fetch, keys), strict=True))

    measurements = {}
    changed = {}
    for instrument, (bars, status, _) in results.items():
        if bars and bars != cached.get(instrument):
            changed[instrument] = {"bars": [bar.model_dump(mode="json") for bar in bars]}
        if status == "ready":
            measurements[instrument] = measure(bars)
    if capture_intelligence:
        archive.capture_scanner_bars(db, owner, day, cached, results)
    put_many(db, owner, "stock-bars", changed)
    benchmark = measurements.get(BENCHMARK)
    group_changes = {}
    for stock in stocks:
        observed = measurements.get(stock["key"])
        if observed and stock["sector"]:
            group_changes.setdefault(stock["sector"], []).append(observed.change)
    sectors = {name: median(values) for name, values in group_changes.items() if len(values) >= 2}
    publishable = now + timedelta(seconds=monotonic() - pacer.started)
    late = publishable >= close or publishable - cutoff > timedelta(minutes=5)
    rows = []
    for stock in stocks:
        instrument = stock["key"]
        _, status, reason = results[instrument]
        observed = measurements.get(instrument)
        row = dict(stock, status=status, reason=reason, score=0,
                   classification="insufficient_data", signal=None)
        if observed:
            row.update(rank(
                observed, benchmark.change if benchmark else None, sectors.get(stock["sector"]),
                spreads.get(instrument), config,
            ))
            row["evidence"].update(
                bar_low=float(observed.bar.low), bar_high=float(observed.bar.high),
            )
            if late and not capture_intelligence:
                row["signal"] = None
            if row["signal"] is not None:
                row["signal"]["reference_price"] = str(observed.bar.close)
        rows.append(row)
    rows.sort(key=lambda row: (-row["score"], row["symbol"]))
    report = {
        "cutoff": key, "universe": config.universe, "threshold": config.threshold,
        "total": len(rows), "scanned": len(measurements) - (BENCHMARK in measurements),
        "stale": sum(row["status"] == "stale" for row in rows),
        "failed": sum(row["status"] == "failed" for row in rows),
        "quote_error": quote_error, "quotes_verified": len(spreads),
        "benchmark_error": results[BENCHMARK][2],
        "benchmark_change_pct": str(benchmark.change) if benchmark else None,
        "unresolved": unresolved,
        "sectors": {name: round(float(value), 4) for name, value in sorted(
            sectors.items(), key=lambda item: -item[1]
        )},
        "stocks": rows,
    }
    if report["scanned"] == 0 and all(not item[0] for item in results.values()):
        raise ProviderError(quote_error or results[BENCHMARK][2] or "scanner_data_unavailable")
    intelligence = None
    if capture_intelligence:
        from app.brokers.upstox.provider import UpstoxProvider
        from app.equity.service import continuous_session_end

        intelligence = {}
        for row in rows:
            if row["signal"] is None:
                continue
            instrument = row["key"]
            quote = None
            if instrument in observations:
                item, received = observations[instrument]
                try:
                    quote = UpstoxProvider.quote_item(instrument, item, received)
                except (KeyError, TypeError, ValueError, OverflowError, OSError):
                    pass
            signal_session_end = next(end for start, end in windows if start < cutoff <= end)
            measurement = measurements[instrument]
            inputs = {
                "indicators": measurement.indicators, "change_pct": measurement.change,
                "relative_volume": measurement.relative_volume, "turnover": measurement.turnover,
                "sector_change_pct": sectors.get(row["sector"]),
                "spread_bps": spreads.get(instrument),
                "benchmark_change_pct": benchmark.change if benchmark else None,
            }
            intelligence[instrument] = (
                measurement.bar, quote, continuous_session_end(signal_session_end),
                publishable, late, inputs,
            )
    finalize(db, owner, report, config, now, close, telegram, intelligence=intelligence)
    close_report(db, owner, day, close, now, telegram)
    return {
        "status": "ok" if report["scanned"] else "warming_up",
        "cutoff": key, "scanned": report["scanned"], "total": report["total"],
        "rss_kib": getrusage(RUSAGE_SELF).ru_maxrss, **provider.client.usage(),
    }
