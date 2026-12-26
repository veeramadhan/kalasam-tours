import logging
from collections import Counter, defaultdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from threading import Event, Thread

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.brokers.base import INDEX_KEYS, IST, MINUTES, Index, Interval, ProviderError
from app.core.exceptions import ApiError
from app.market_data.candles import candle_slots
from app.market_data.service import quote_quality
from app.models import AgentRecord, AgentState, PaperRisk, ResearchSession
from app.paper.engine import DAILY_LOSS, MAX_ENTRIES
from app.research.history import grid
from app.research.indicators import features
from app.research.jobs import AUTOMATED_SYNC, enqueue
from app.research.strategies import STRATEGIES, signal


class Configuration(BaseModel):
    indexes: list[Index] = Field(
        default_factory=lambda: list(INDEX_KEYS), min_length=1, max_length=2
    )
    interval: Interval = "15m"
    strategies: list[str] = Field(
        default_factory=lambda: ["ema", "opening-range", "mean-reversion", "previous-day"],
        min_length=1,
        max_length=len(STRATEGIES),
    )
    horizons: list[int] = Field(default_factory=lambda: [1, 3], min_length=1, max_length=4)
    options_minutes: int = Field(default=30, ge=15, le=120)
    premarket_minutes: int = Field(default=15, ge=5, le=60)
    sync_history: bool = False
    retention_days: int = Field(default=30, ge=7, le=180)

    @model_validator(mode="after")
    def validate_selection(self):
        for items in (self.indexes, self.strategies, self.horizons):
            if len(set(items)) != len(items):
                raise ValueError("Duplicate selection")
        if set(self.strategies) - STRATEGIES.keys() or any(not 1 <= h <= 12 for h in self.horizons):
            raise ValueError("Unsupported strategy or horizon")
        return self


    def scheduled(self):
        return self.model_copy(
            update={"interval": "15m", "indexes": list(INDEX_KEYS), "sync_history": False}
        )


def record(db, user, kind, key, payload):
    result = db.execute(
        insert(AgentRecord)
        .values(user_id=user, kind=kind, key=key, payload=payload)
        .on_conflict_do_nothing(index_elements=["user_id", "kind", "key"])
        .returning(AgentRecord.id)
    )
    return result.scalar_one_or_none()


def notify(db, user, key, message, severity="info"):
    record(db, user, "notification", key, {"message": message, "severity": severity})


def records(user, kind):
    return select(AgentRecord).where(AgentRecord.user_id == user, AgentRecord.kind == kind)


def schedule(now, windows, step, preparation):
    """Return the active task and next verified boundary for an exchange day."""
    slots = candle_slots(windows, step)
    completed = [stamp for stamp, end in slots.items() if end <= now]
    for start, end in sorted(windows):
        if now < start:
            prepare = start - timedelta(minutes=preparation)
            return "waiting", prepare if now < prepare else start, start if now >= prepare else None
        if now < end:
            following = next(end for end in slots.values() if end > now)
            return "open", following, completed[-1] if completed else None
    return "closed", None, None


def permission(db, user, paper, market_session):
    account = paper.account(db, user)
    risk = db.get(PaperRisk, account.id)
    position = paper.open_position(db, account)
    day = paper.day(db, account, paper.clock(), account.cash_balance)
    checks = {
        "automatic_entries": "disabled",
        "kill_switch": "clear" if risk and not risk.killed else "blocked",
        "verified_session": "open" if market_session == "open" else "blocked",
        "executable_depth": "unverified_depth",
        "displayed_liquidity": "unverified",
        "instrument_eligibility": "requires_contract",
        "exchange_lot_size": "requires_contract",
        "capital_affordability": "requires_order_preview",
        "daily_risk_budget": (
            "blocked"
            if day and (day.breached or account.cash_balance <= day.opening_equity - DAILY_LOSS)
            else "requires_order_preview"
        ),
        "maximum_entries": "blocked" if day and day.entries >= MAX_ENTRIES else "clear",
        "open_position_limit": "blocked" if position else "clear",
        "approved_strategy": "research_only",
        "required_model": "not_evaluated",
    }
    reason = "kill_switch" if checks["kill_switch"] == "blocked" else "unverified_depth"
    return {"eligible": False, "reason": reason, "checks": checks}


def classify(values):
    ema = values["ema"]
    if ema[50] is None:
        return "insufficient_history"
    if ema[9] > ema[20] > ema[50]:
        return "bullish"
    if ema[9] < ema[20] < ema[50]:
        return "bearish"
    return "neutral"


def outcome(bars, stamp, step, horizon, close):
    indexed = {bar.observed_at: bar for bar in bars}
    if not all(stamp + step * offset in indexed for offset in range(1, horizon + 1)):
        return None
    onward = indexed[stamp + step * horizon]
    change = onward.close - close
    return {
        "points": str(change),
        "direction": "up" if change > 0 else "down" if change < 0 else "flat",
        "observed_at": onward.observed_at.isoformat(),
    }


class AgentWorker:
    def __init__(self, engine, market, paper):
        self.engine, self.market, self.paper = engine, market, paper
        self.stop = Event()
        self.thread = Thread(target=self.run, name="research-agent", daemon=True)

    def run(self):
        while not self.stop.is_set():
            try:
                self.tick(datetime.now(UTC))
            except Exception:
                # The age of the durable heartbeat exposes a failed or unavailable worker.
                logging.getLogger(__name__).exception("Research worker cycle failed")
            self.stop.wait(10)

    def tick(self, now):
        with Session(self.engine) as db, db.begin():
            if not db.scalar(text("select pg_try_advisory_xact_lock(870108)")):
                return
            state = db.scalar(
                select(AgentState)
                .where(AgentState.mode == "running")
                .with_for_update(skip_locked=True)
            )
            if state is None:
                return
            previous = state.runtime
            state.heartbeat = now
            if (previous.get("retry_at") or "") > now.isoformat():
                return
            config = Configuration.model_validate(state.config)
            try:
                with db.begin_nested():
                    state.runtime = self.cycle(db, state.user_id, config, previous, now)
            except ProviderError as error:
                failures = previous.get("failures", 0) + 1
                state.runtime = {
                    **previous,
                    "state": "data_unavailable",
                    "session": "unknown",
                    "error": error.code,
                    "freshness": "unavailable",
                    "candle_statuses": {},
                    "nse_windows": [],
                    "failures": failures,
                    "retry_at": (
                        now + timedelta(seconds=min(300, 10 * 2 ** min(failures, 5)))
                    ).isoformat(),
                }
                if previous.get("state") != "data_unavailable":
                    notify(db, state.user_id, now.isoformat(), error.code, "warning")
                record(db, state.user_id, "activity", now.isoformat(), {"error": error.code})

    def cycle(self, db, user, config, prior, now):
        provider = self.market.provider
        if provider.source != "upstox":
            raise ProviderError("offline_source")
        windows = provider.session_windows(now, "NSE")
        step = timedelta(minutes=MINUTES[config.interval])
        session, following, target = schedule(now, windows, step, config.premarket_minutes)
        day = now.astimezone(IST).date()
        stamp = day.isoformat()
        if not windows:
            session = "no_session"
        status = {
            **prior,
            "state": "monitoring" if session == "open" else "waiting_for_market",
            "session": session,
            "next_task": (
                following or datetime.combine(day + timedelta(days=1), time.min, IST)
            ).isoformat(),
            "failures": 0,
            "retry_at": None,
            "error": None,
            "stream": self.market.stream_status,
            "candle_statuses": {},
            "nse_windows": [[start.isoformat(), end.isoformat()] for start, end in windows],
        }
        if session != prior.get("session"):
            notify(db, user, f"session:{stamp}:{session}", f"NSE session {session}")
        stream = status["stream"]
        if stream != prior.get("stream") and stream == "disconnected":
            notify(db, user, now.isoformat(), "Upstox streaming disconnected", "warning")
        derivatives = self.market.session(now, "NFO") if session == "open" else "closed"
        gate = permission(db, user, self.paper, derivatives)
        if gate["reason"] != prior.get("rejection"):
            notify(db, user, now.isoformat(), gate["reason"], "warning")
        status["rejection"] = gate["reason"]
        status["execution_eligible"] = False
        if session == "waiting" and target is not None:
            record(db, user, "job", f"prepare:{stamp}", {"state": "completed", "task": "prepare"})
        existing_report = session == "closed" and db.scalar(
            records(user, "report").where(AgentRecord.key == stamp)
        )
        if session == "closed" and not existing_report:
            slots = candle_slots(windows, step)
            final_target = max(slots)
            last_end = slots[final_target]
            final_pending = False
            if now - last_end < timedelta(minutes=3):
                for index in config.indexes:
                    per_index = dict(status)
                    try:
                        with db.begin_nested():
                            self.monitor_index(
                                db, user, config, per_index, index, windows, final_target, step,
                                now, self.market.candle_data.snapshot(index, config.interval, now),
                                allow_signals=False,
                            )
                    except ProviderError:
                        final_pending |= now - last_end < timedelta(seconds=90)
                    else:
                        status.update(per_index)
            if final_pending:
                # Commit work for indexes whose final candle has arrived while
                # giving the other indexes a bounded chance to catch up.
                status["freshness"] = "outside_monitoring_window"
                return status
            cycles = list(
                db.scalars(
                    records(user, "cycle").where(AgentRecord.key.startswith(stamp)).limit(1000)
                )
            )
            summary = summarize(cycles)
            if record(db, user, "report", stamp, summary):
                notify(db, user, f"report:{stamp}", "Daily research report available")
                db.execute(
                    delete(AgentRecord).where(
                        AgentRecord.user_id == user,
                        AgentRecord.kind.in_(["activity", "notification"]),
                        AgentRecord.created_at < now - timedelta(days=config.retention_days),
                    )
                )
        if session == "open" and following is not None:
            next_candle = next(
                stamp for stamp, end in candle_slots(windows, step).items() if end == following
            )
            for index in config.indexes:
                record(
                    db,
                    user,
                    "job",
                    candle_key(next_candle, index, config.interval),
                    {
                        "state": "pending",
                        "task": "candle",
                        "due": following.astimezone(UTC).isoformat(),
                    },
                )
        cutoff = (
            candle_slots(windows, step)[target]
            if session == "open" and target else now - timedelta(minutes=3)
        )
        for pending in db.scalars(
            records(user, "job").where(
                AgentRecord.payload["state"].astext == "pending",
                AgentRecord.payload["due"].astext < cutoff.astimezone(UTC).isoformat(),
            )
        ):
            pending.payload = {**pending.payload, "state": "missed"}
        if config.sync_history and session == "closed":
            self.schedule_sync(db, user, config, now)
        if session != "open" or self.stop.is_set():
            status["freshness"] = "outside_monitoring_window"
            return status
        errors = {}
        for index in config.indexes:
            if self.stop.is_set():
                break
            snapshot = self.market.candle_data.snapshot(index, config.interval, now)
            latest = snapshot.candles[-1].observed_at if snapshot.candles else None
            status["candle_statuses"][index] = {
                "start": latest.isoformat() if latest else None,
                "completed": snapshot.completed_at.isoformat() if snapshot.completed_at else None,
                "close": str(snapshot.candles[-1].close) if latest else None,
                "expected": snapshot.expected_at.isoformat() if snapshot.expected_at else None,
                "freshness": snapshot.freshness,
                "error": snapshot.error,
            }
            if target is None:
                continue
            per_index = dict(status)
            try:
                with db.begin_nested():
                    self.monitor_index(
                        db, user, config, per_index, index, windows, target, step, now, snapshot
                    )
            except ProviderError as error:
                errors[index] = error.code
            else:
                status.update(per_index)
        if target is None:
            status["freshness"] = "outside_monitoring_window"
            return status
        if status.get("stale_indexes"):
            status.update(state="data_unavailable", freshness="partial_or_unavailable")
        if errors:
            failures = prior.get("failures", 0) + 1
            status.update(
                state="data_unavailable",
                freshness="partial_or_unavailable",
                error=", ".join(f"{index}: {reason}" for index, reason in errors.items()),
                failures=failures,
                retry_at=(
                    now + timedelta(seconds=min(120, 10 * 2 ** min(failures, 4)))
                ).isoformat(),
            )
            for index, reason in errors.items():
                if reason != "completed_candle_pending" and status["error"] != prior.get("error"):
                    notify(db, user, f"failure:{now.isoformat()}:{index}", reason, "warning")
        return status

    def schedule_sync(self, db, user, config, now):
        # Historical research accepts dates before today. Confirm the last
        # trading date with the same exchange calendar before delegating.
        today = now.astimezone(IST).date()
        for days_ago in range(1, 8):
            day = today - timedelta(days=days_ago)
            try:
                windows = self.market.provider.session_windows(
                    datetime.combine(day, time.min, IST), "NSE"
                )
            except ProviderError:
                return
            if windows:
                break
        else:
            return
        date = day.isoformat()
        for index in config.indexes:
            key = f"sync:{date}:{index}:{config.interval}"
            if db.scalar(records(user, "job").where(AgentRecord.key == key)):
                continue
            try:
                job = enqueue(
                    db,
                    user,
                    AUTOMATED_SYNC,
                    {
                        "index": index,
                        "interval": config.interval,
                        "start": date,
                        "end": date,
                    },
                    commit=False,
                )
            except ApiError as error:
                if error.code != "research_queue_full":
                    raise
                return
            record(
                db,
                user,
                "job",
                key,
                {
                    "state": "delegated",
                    "task": "history_sync",
                    "research_job_id": str(job.id),
                },
            )

    def monitor_index(
        self, db, user, config, status, index, windows, target, step, now, snapshot,
        *, allow_signals=True, check_options=True, notify_regime=True, replace_unavailable=False,
    ):
        key = candle_key(target, index, config.interval)
        job = db.scalar(records(user, "job").where(AgentRecord.key == key))
        if job and job.payload["state"] == "cancelled":
            return
        completion = candle_slots(windows, step)[target]
        day = now.astimezone(IST).date()
        groups = defaultdict(list)
        for bar in snapshot.candles:
            groups[bar.observed_at.astimezone(IST).date()].append(bar)
        for row in db.scalars(
            records(user, "signal").where(AgentRecord.key.startswith(day.isoformat())).limit(1000)
        ):
            payload = row.payload
            if payload["index"] != index or payload["interval"] != config.interval:
                continue
            outcomes = dict(payload["outcomes"])
            for horizon in payload["horizons"]:
                if str(horizon) in outcomes:
                    continue
                result = outcome(
                    groups.get(day, []),
                    datetime.fromisoformat(payload["candle"]),
                    step,
                    horizon,
                    Decimal(payload["close"]),
                )
                if result:
                    outcomes[str(horizon)] = result
            minute_outcomes = dict(payload.get("minute_outcomes", {}))
            origin = datetime.fromisoformat(payload["candle"])
            for minutes in (15, 45):
                elapsed = timedelta(minutes=minutes)
                if str(minutes) in minute_outcomes or elapsed % step:
                    continue
                origin_completion = datetime.fromisoformat(
                    payload["completed_at"]
                ) if payload.get("completed_at") else origin + step
                if candle_slots(windows, step).get(origin + elapsed) != origin_completion + elapsed:
                    continue
                if completion < origin_completion + elapsed:
                    continue
                result = outcome(
                    groups[day], origin, step, elapsed // step, Decimal(payload["close"])
                )
                if result:
                    minute_outcomes[str(minutes)] = result
            if outcomes != payload["outcomes"] or minute_outcomes != payload.get(
                "minute_outcomes", {}
            ):
                row.payload = {**payload, "outcomes": outcomes, "minute_outcomes": minute_outcomes}

        current = [bar for bar in groups[day] if bar.observed_at <= target]
        if (
            snapshot.freshness != "latest_completed"
            or not current
            or current[-1].observed_at != target
        ):
            if job and job.payload["state"] != "pending":
                raise ProviderError(snapshot.error or "completed_candle_pending")
            if now - completion < timedelta(seconds=90):
                raise ProviderError(snapshot.error or "completed_candle_pending")
            finish_job(db, user, key, job, "missed")
            record(db, user, "cycle", key, {"available": False, "candidates": 0})
            stale = set(status.get("stale_indexes", []))
            if index not in stale:
                notify(db, user, f"stale:{key}", f"{index} completed candle unavailable", "warning")
            status["stale_indexes"] = sorted(stale | {index})
            status["state"] = "data_unavailable"
            status["freshness"] = "unavailable"
            return
        status["stale_indexes"] = [
            item for item in status.get("stale_indexes", []) if item != index
        ]
        status.update(last_candle=target.isoformat(), freshness="latest_completed")
        if job and job.payload["state"] != "pending" and not (
            replace_unavailable and job.payload["state"] == "missed"
        ):
            return
        if [bar.observed_at for bar in current] != [
            stamp for stamp in candle_slots(windows, step) if stamp <= target
        ]:
            raise ProviderError("incomplete_session")
        groups[day] = current
        _, bars, values = list(
            features(sorted(groups.items()), max(1, timedelta(minutes=15) // step))
        )[-1]
        regime = classify(values[-1])
        regimes = dict(status.get("regimes", {}))
        if notify_regime and regimes.get(index) != regime:
            notify(db, user, f"regime:{key}", f"{index} regime {regime}")
        regimes[index] = regime
        status["regimes"] = regimes
        names = []
        # Previous-day breakout is evaluated only against the verified session grid.
        prior_day = max((value for value in groups if value < day), default=None)
        calendar = db.get(ResearchSession, prior_day) if prior_day else None
        intervening = (
            list(
                db.scalars(
                    select(ResearchSession).where(
                        ResearchSession.day > prior_day, ResearchSession.day < day
                    )
                )
            )
            if prior_day
            else []
        )
        previous_verified = bool(
            calendar
            and len(calendar.windows) == 1
            and list(grid(calendar.windows, config.interval))
            == [item.observed_at for item in groups[prior_day]]
            and (day - prior_day).days == 1 + len(intervening)
            and all(not entry.windows for entry in intervening)
        )
        signal_timely = now - completion <= timedelta(seconds=120)
        if (
            allow_signals
            and signal_timely
            and len(bars) >= 2
            and bars[-2].observed_at + step == target
        ):
            for strategy in config.strategies:
                if strategy == "previous-day" and not previous_verified:
                    continue
                if strategy in ("opening-range", "vwap"):
                    start = next(start for start, end in windows if start <= target < end)
                    prefix = [bar for bar in bars if bar.observed_at >= start]
                    if len(prefix) != (target - start) // step + 1 or len(prefix) != len(bars):
                        continue
                entry, _ = signal(strategy, bars[-1], bars[-2], values[-1], values[-2], 30)
                if not entry:
                    continue
                evidence = {
                    name: str(values[-1][name])
                    for name in ("rsi", "atr", "opening_high")
                    if values[-1][name] is not None
                }
                payload = {
                    "index": index,
                    "interval": config.interval,
                    "strategy": strategy,
                    "version": "1",
                    "candle": target.isoformat(),
                    "completed_at": completion.isoformat(),
                    "session_end": next(end.isoformat() for start, end in windows
                                        if start <= target < end),
                    "regime": regime,
                    "direction": "bullish",
                    "close": str(bars[-1].close),
                    "evidence": evidence,
                    "freshness": "latest_completed",
                    "eligible": False,
                    "rejection": status["rejection"],
                    "model_version": None,
                    "horizons": config.horizons,
                    "outcomes": {},
                }
                if record(db, user, "signal", f"{key}:{strategy}:1", payload):
                    notify(db, user, f"signal:{key}:{strategy}", f"{index} {strategy} candidate")
                names.append(strategy)
        finish_job(db, user, key, job, "completed")
        cycle = {
            "available": True,
            "index": index,
            "regime": regime,
            "candidates": len(names),
            "rejection": status["rejection"] if names else None,
            "strategies": names,
            "signal_eligible": allow_signals and signal_timely,
        }
        saved = record(db, user, "cycle", key, cycle)
        if not saved and replace_unavailable:
            previous = db.scalar(records(user, "cycle").where(AgentRecord.key == key))
            if previous and not previous.payload["available"]:
                previous.payload = cycle
        status.update(
            last_candle=target.isoformat(),
            last_cycle=now.isoformat(),
            freshness="latest_completed",
        )
        if names:
            status["state"] = "research_candidate_detected"
            status["execution_eligible"] = False
        if allow_signals and check_options:
            self.options(db, user, config, index, status, now)

    def options(self, db, user, config, index, status, now):
        snapshots = dict(status.get("options", {}))
        previous = snapshots.get(index, {})
        if previous and now - datetime.fromisoformat(previous["checked_at"]) < timedelta(
            minutes=config.options_minutes
        ):
            return
        instruments = self.market.instruments(index, now)
        expiry = instruments.expiries[0] if instruments.expiries else None
        snapshot = self.market.options(index, expiry, now) if expiry else None
        quote_snapshot = {}
        try:
            quote = self.market.provider.quote(INDEX_KEYS[index])
        except ProviderError as error:
            quote_snapshot = {"quality": "unavailable", "error": error.code}
        else:
            quality = quote_quality(quote, now, self.market.max_age)
            quote_snapshot = {
                "quality": quality,
                "observed_at": quote.observed_at.isoformat() if quote.observed_at else None,
                "price": str(quote.price) if quality in ("fresh", "stale") else None,
            }
            if quality == "stale" and previous.get("underlying", {}).get("quality") != "stale":
                notify(
                    db,
                    user,
                    f"stale_quote:{index}:{now.isoformat()}",
                    f"{index} index quote is stale",
                    "warning",
                )
        snapshots[index] = {
            "checked_at": now.isoformat(),
            "underlying": quote_snapshot,
            "expiry": expiry.isoformat() if expiry else None,
            "rows": len(snapshot.rows) if snapshot else 0,
            "quality": snapshot.quality if snapshot else None,
            "error": snapshot.error if snapshot else instruments.error or "expiry_unavailable",
        }
        status["options"] = snapshots


def candle_key(stamp, index, interval):
    return f"{stamp.astimezone(IST).isoformat()}:{index}:{interval}"


def finish_job(db, user, key, job, state):
    if job:
        job.payload = {**job.payload, "state": state}
    else:
        record(db, user, "job", key, {"state": state, "task": "candle"})


def summarize(cycles):
    payloads = [row.payload for row in cycles]
    available = sum(bool(item["available"]) for item in payloads)
    return {
        "cycles": len(payloads),
        "available": available,
        "candidates": sum(item["candidates"] for item in payloads),
        "abstentions": sum(
            item["available"] and item.get("signal_eligible", True) and not item["candidates"]
            for item in payloads
        ),
        "regimes": dict(Counter(item["regime"] for item in payloads if "regime" in item)),
        "rejections": dict(
            Counter(item["rejection"] for item in payloads if item.get("rejection"))
        ),
    }



def scheduled_health(state, now):
    if not state or state.mode != "running":
        return "inactive"
    runtime = state.runtime
    expected = runtime.get("next_task") if runtime.get("scheduled") else None
    if runtime.get("scheduled") and runtime.get("state") == "data_unavailable":
        return "market_data_unavailable"
    if not expected or now >= datetime.fromisoformat(expected):
        return "slot_missing"
    return "healthy"


def status_view(state, now, *, cloud=False):
    if state is None:
        result = {"mode": "disabled", "state": "disabled", "config": Configuration().model_dump()}
        return {**result, "scheduled": True, "health": "inactive"} if cloud else result
    runtime = state.runtime
    heartbeat = state.heartbeat
    live = (
        scheduled_health(state, now) in ("healthy", "market_data_unavailable")
        if cloud else heartbeat and now - heartbeat < timedelta(seconds=90)
    )
    return {
        **runtime,
        "candle_statuses": runtime.get("candle_statuses", {}) if live else {},
        "mode": state.mode,
        "config": Configuration.model_validate(state.config).scheduled().model_dump()
        if cloud else state.config,
        "heartbeat": heartbeat,
        **({"scheduled": True, "health": scheduled_health(state, now)} if cloud else {}),
        "state": (
            runtime.get("state", "starting") if live else "recovering" if heartbeat else "starting"
        )
        if state.mode == "running"
        else state.mode,
    }


def state_for_update(db, user):
    db.execute(
        insert(AgentState)
        .values(user_id=user, mode="disabled", config=Configuration().model_dump(), runtime={})
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    return db.get(AgentState, user, with_for_update=True)


def verify_state(state):
    if state.mode == "running":
        raise ApiError(
            409, "agent_running", "Pause or stop monitoring before changing configuration."
        )
