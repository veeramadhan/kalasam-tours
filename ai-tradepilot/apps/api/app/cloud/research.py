import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from time import monotonic

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.agent.service import AgentWorker, Configuration, candle_key, record, records, summarize
from app.brokers.base import AUTH_ERRORS, INDEX_KEYS, IST, MINUTES, ProviderError
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.provider import UpstoxProvider
from app.cloud import evidence
from app.cloud.coverage import research_counts
from app.cloud.storage import categorize, usage
from app.cloud.telegram import deliver
from app.config import Settings
from app.core.database import build_engine
from app.market_data.candles import candle_slots
from app.market_data.service import MarketService, quote_quality
from app.market_data.storage import MarketStorage, observation, persist_observations
from app.ml.contracts import InferenceRequest
from app.ml.inference import current_model, inference
from app.models import AgentRecord, AgentState, Instrument, ResearchSession
from app.research.contracts import Window
from app.research.history import persist_day
from app.services.health import schema_state_on_connection

STEP = timedelta(minutes=15)
ELIGIBILITY = timedelta(minutes=2)
LOCK = 870108
PROVIDER_ERRORS = AUTH_ERRORS | {
    "disconnected", "expiry_unavailable", "instrument_mismatch", "instrument_unavailable",
    "malformed_response", "missing_data", "rate_limited", "upstream_unavailable",
}


@dataclass
class Progress:
    stage: str = "settings_validation"


def provider_category(error):
    return error.code if error.code in PROVIDER_ERRORS else "provider_failure"


def recent_days(prior, today):
    previous = prior.get("cloud_day")
    start = date.fromisoformat(previous) if previous else today
    start = max(today - timedelta(days=6), min(start, today))
    days = {start + timedelta(days=i) for i in range((today - start).days + 1)}
    days.update(date.fromisoformat(value) for value in prior.get("recovery_days", []))
    return sorted(day for day in days if today - timedelta(days=6) <= day <= today)


def next_check(day, windows, now):
    if windows:
        checks = {start for start, _ in windows}
        checks.update(
            end + ELIGIBILITY for end in candle_slots(windows, STEP).values() if end > now
        )
        checks.add(max(end for _, end in windows) + timedelta(minutes=5))
        upcoming = [stamp for stamp in checks if stamp > now]
        if upcoming:
            return min(upcoming)
    tomorrow = day + timedelta(days=1)
    while tomorrow.weekday() >= 5:
        tomorrow += timedelta(days=1)
    return datetime.combine(tomorrow, time(9, 5), IST)


def receipt_runs(bars):
    runs = []
    for bar in bars:
        stamp = bar.received_at.astimezone(UTC).isoformat()
        if runs and runs[-1][0] == stamp:
            runs[-1][1] += 1
        else:
            runs.append([stamp, 1])
    return runs


def model_result(engine, db, market, owner, index, now, snapshot):
    scope = InferenceRequest(index=index, interval="15m")
    model = current_model(db, owner, scope)
    provenance = {}

    def capture(window, history, excluded, digest, schedule):
        provenance.update(
            {
                "window": window.model_dump(mode="json"),
                "history": evidence.inputs(
                    db, index, [bar for _, bars, _ in history for bar in bars]
                ),
                "fingerprint": digest,
                "excluded": excluded,
                "boundaries": [day.isoformat() for day, _, boundary in history if boundary],
                "sessions": {
                    day.isoformat(): [stamp.isoformat() for stamp in stamps]
                    for day, stamps in schedule.items()
                },
            }
        )

    result = inference(
        engine, market.candle_data, scope, model, now, snapshot=snapshot, capture=capture
    )
    return {
        "result": result,
        "request": scope.model_dump(mode="json"),
        "artifact_checksum": model.checksum if model else None,
        "feature_schema": model.feature_schema if model else None,
        "input": evidence.store(db, provenance) if provenance else None,
    }


class ScheduledResearch:
    def __init__(
        self, engine, market, *, clock=lambda: datetime.now(UTC), capture_quote=False,
        token_expires_on=None,
    ):
        self.engine, self.market, self.clock = engine, market, clock
        self.agent = AgentWorker(engine, market, None)
        self.capture_quote = capture_quote
        self.token_expires_on = token_expires_on

    def run(self, *, day_override=None, progress=None):
        progress = progress or Progress()
        started = self.clock()
        today = started.astimezone(IST).date()
        with Session(self.engine) as db, db.begin():
            progress.stage = "database_connection"
            db.connection()
            progress.stage = "agent_state_loading"
            db.execute(text("SET LOCAL statement_timeout = '15s'"))
            db.execute(text("SET LOCAL lock_timeout = '3s'"))
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK}):
                return {"status": "busy"}
            state = db.execute(
                select(AgentState).where(AgentState.mode == "running").with_for_update()
            ).scalar_one_or_none()
            if state is None:
                return {
                    "status": "inactive", "stage": progress.stage,
                    "category": "no_running_agent", "storage": usage(db),
                }
            config = Configuration.model_validate(state.config).scheduled()
            days = [day_override] if day_override else recent_days(state.runtime, today)
            progress.stage = "research_execution"
            storage = usage(db)
            result = {"status": "ok", "processed": 0, "missed": 0, "late": 0, "storage": storage}
            previous_day = state.runtime.get("cloud_day")
            if day_override is None and previous_day and previous_day < days[0].isoformat():
                gap_end = (days[0] - timedelta(days=1)).isoformat()
                record(
                    db,
                    state.user_id,
                    "activity",
                    f"cloud-gap:{previous_day}:{gap_end}",
                    {
                        "action": "schedule_gap",
                        "from": previous_day,
                        "through": gap_end,
                        "reason": "outside_bounded_reconciliation",
                    },
                )
                result["gap_through"] = gap_end
            recovery = set(days) - {today}
            ordered = [today, *sorted(recovery)[:2]] if day_override is None else days
            budget_start = monotonic()
            for day in ordered:
                if day != ordered[0] and monotonic() - budget_start >= 60:
                    break
                day_result = {**result, "processed": 0, "missed": 0, "late": 0, "recovered": 0}
                try:
                    with db.begin_nested():
                        runtime = self.process_day(
                            db, state.user_id, day, config, day_result, state.runtime, progress
                        )
                except ProviderError as error:
                    category = provider_category(error)
                    failed_stage = progress.stage
                    progress.stage = "research_execution"
                    recovery.add(day)
                    if day == today:
                        state.runtime = {
                            **state.runtime, "scheduled": True, "state": "data_unavailable",
                            "error": category, "stream": "disabled",
                        }
                    result.update(
                        status="provider_error", stage=failed_stage, category=category,
                        error=category,
                    )
                    continue
                for key in ("processed", "missed", "late", "recovered"):
                    result[key] = result.get(key, 0) + day_result[key]
                if not runtime.get("incomplete_slots"):
                    recovery.discard(day)
                if day != today:
                    continue
                if runtime.get("incomplete_slots"):
                    recovery.add(day)
                if "upstox_check" in day_result:
                    result["upstox_check"] = day_result["upstox_check"]
                state.runtime = {
                    **runtime, "cloud_day": today.isoformat(),
                    "last_successful_cycle": (
                        self.clock().isoformat()
                        if runtime.get("state") != "data_unavailable"
                        and "upstox_check" not in day_result
                        else state.runtime.get("last_successful_cycle")
                    ),
                }
                result.update(
                    session=runtime.get("session"), last_candle=runtime.get("last_candle"),
                )
                if runtime["state"] == "waiting_for_market" and not result["processed"]:
                    result.update(status="skipped", reason=runtime["session"])
            if day_override is None:
                state.runtime = {
                    **state.runtime, "recovery_days": [day.isoformat() for day in sorted(recovery)],
                }
            state.heartbeat = self.clock()
            result["heartbeat"] = state.heartbeat.isoformat()
            if result["status"] == "skipped" and result["processed"]:
                result.update(status="ok")
                result.pop("reason", None)
            return result

    def process_day(self, db, owner, day, config, result, previous, progress):
        now = self.clock()
        today = now.astimezone(IST).date()
        progress.stage = "market_session_lookup"
        windows = sorted(
            self.market.provider.session_windows(datetime.combine(day, time.min, IST), "NSE")
        )
        progress.stage = "research_execution"
        slots = candle_slots(windows, STEP)
        windows_json = [[start.isoformat(), end.isoformat()] for start, end in windows]
        db.execute(
            insert(ResearchSession).values(day=day, windows=windows_json).on_conflict_do_nothing()
        )
        due = {stamp: end for stamp, end in slots.items() if end <= now}
        opened = any(start <= now < end for start, end in windows)
        closed = bool(windows and now >= max(end for _, end in windows))
        runtime = {
            "scheduled": True,
            "state": "monitoring" if opened else "waiting_for_market",
            "session": "open"
            if opened
            else "closed"
            if closed
            else "waiting"
            if windows
            else "no_session",
            "stream": "disabled",
            "execution_eligible": False,
            "rejection": "unverified_depth",
            "nse_windows": windows_json,
            "next_task": next_check(day, windows, now).isoformat(),
            "candle_statuses": {},
            "last_cycle": now.isoformat(),
        }
        premarket = previous.get("premarket") or {}
        if premarket.get("day") == day.isoformat():
            runtime["premarket"] = premarket
        if day == today and windows and windows[0][0] - timedelta(hours=1) <= now < windows[0][0]:
            if premarket.get("day") != day.isoformat() or premarket.get("upstox") != "ok":
                try:
                    for key in INDEX_KEYS.values():
                        self.market.provider.quote(key)
                    auth = "ok"
                except ProviderError as error:
                    auth = provider_category(error)
                    result["upstox_check"] = {
                        "stage": progress.stage, "category": auth,
                    }
                runtime["premarket"] = {
                    "day": day.isoformat(),
                    "upstox": auth,
                    "expires_on": self.token_expires_on.isoformat()
                    if self.token_expires_on else None,
                }
        if not due:
            return runtime

        prefix = day.isoformat()
        known = {
            row.key: row
            for row in db.scalars(
                records(owner, "cloud-slot").where(AgentRecord.key.startswith(prefix))
            )
        }
        expected = {candle_key(stamp, index, "15m") for stamp in due for index in INDEX_KEYS}
        if all(key in known and known[key].payload["state"] != "missing" for key in expected):
            if closed:
                self.close_report(db, owner, day, slots, known)
            if previous.get("cloud_day") == prefix:
                runtime["candle_statuses"] = previous.get("candle_statuses", {})
            return {**runtime, "freshness": "latest_completed", "last_candle": max(due).isoformat()}

        # Historical catch-up never treats an intraday response for another date as a bar.
        as_of = now if day == today else max(slots.values()) + ELIGIBILITY
        for index in INDEX_KEYS:
            snapshot = self.market.candle_data.snapshot(index, "15m", as_of)
            if snapshot.error in AUTH_ERRORS:
                raise ProviderError(snapshot.error)
            current = {
                bar.observed_at: bar
                for bar in snapshot.candles
                if bar.observed_at in due and bar.received_at >= due[bar.observed_at]
            }
            self.persist_completed(db, index, current)
            if closed and len(windows) == 1 and current.keys() == slots.keys():
                # This day is verified closed even when its IST date is still today.
                scope = Window.model_construct(index=index, interval="15m", start=day, end=day)
                incoming = {
                    stamp: (bar.open, bar.high, bar.low, bar.close, bar.volume)
                    for stamp, bar in current.items()
                }
                persist_day(db, scope, day, windows_json, incoming, 0, 0)
            for stamp, end in reversed(list(due.items())):
                key = candle_key(stamp, index, "15m")
                existing = known.get(key)
                if existing is not None and existing.payload["state"] != "missing":
                    continue
                observed = self.clock()
                timely = (
                    existing is None and day == today and stamp == max(due)
                    and observed - end <= ELIGIBILITY
                )
                ready = all(expected in current for expected in due if expected <= stamp)
                if timely and snapshot.freshness != "latest_completed":
                    ready = False
                if existing is not None and not ready:
                    continue
                if not ready and timely and observed < end + ELIGIBILITY:
                    runtime["state"] = "data_unavailable"
                    continue
                slot_state = (
                    "missing"
                    if not ready
                    else "closed"
                    if end == max(slots.values())
                    else "timely"
                    if timely
                    else "late"
                )
                payload = {
                    "state": slot_state, "due": end.isoformat(),
                    "processed_at": observed.isoformat(),
                    "on_time": ready and day == today and observed - end <= ELIGIBILITY,
                    "close": str(current[stamp].close) if ready else None,
                }
                if existing is None:
                    identifier = record(db, owner, "cloud-slot", key, payload)
                    if identifier is None:
                        continue
                    known[key] = db.get(AgentRecord, identifier)
                else:
                    existing.payload = {
                        **payload, "first_missed_at": existing.payload["processed_at"],
                        "recovered_at": observed.isoformat(), "on_time": False,
                    }
                    result["recovered"] += 1
                result["processed"] += 1
                if not ready:
                    result["missed"] += 1
                    runtime["state"] = "data_unavailable"
                    record(
                        db,
                        owner,
                        "cycle",
                        key,
                        {
                            "available": False,
                            "candidates": 0,
                            "index": index,
                            "reason": snapshot.error or "incomplete_session",
                        },
                    )
                    continue
                result["late"] += slot_state == "late"
                research_status = runtime if stamp == max(due) else dict(runtime)
                self.evaluate(
                    db,
                    owner,
                    config,
                    research_status,
                    index,
                    windows,
                    stamp,
                    end,
                    observed if day == today else end + ELIGIBILITY,
                    snapshot,
                    current,
                    slot_state,
                    optional_capture=result["storage"]["optional_capture_allowed"],
                    recovered=existing is not None,
                )
            self.reconcile_outcomes(db, owner, index, prefix, current, windows, due)
            latest = current[max(current)] if current else None
            runtime["candle_statuses"][index] = {
                "start": latest.observed_at.isoformat() if latest else None,
                "completed": due[latest.observed_at].isoformat() if latest else None,
                "close": str(latest.close) if latest else None,
                "expected": max(due.values()).isoformat(),
                "freshness": "latest_completed" if max(due) in current else "unavailable",
                "error": snapshot.error,
            }
        incomplete = sum(
            key not in known or known[key].payload["state"] == "missing" for key in expected
        )
        runtime["incomplete_slots"] = incomplete
        if closed and (not incomplete or now >= max(due.values()) + ELIGIBILITY):
            self.close_report(db, owner, day, slots, known)
        if not incomplete and all(
            item["freshness"] == "latest_completed" for item in runtime["candle_statuses"].values()
        ):
            runtime["last_candle"] = max(due).isoformat()
            runtime["freshness"] = "latest_completed"
        else:
            runtime["state"] = "data_unavailable"
            runtime["freshness"] = "unavailable"
        runtime["next_task"] = next_check(day, windows, self.clock()).isoformat()
        return runtime

    def evaluate(
        self,
        db,
        owner,
        config,
        runtime,
        index,
        windows,
        stamp,
        end,
        now,
        snapshot,
        current,
        slot_state,
        *,
        optional_capture,
        recovered,
    ):
        prefix = [
            bar
            for bar in snapshot.candles
            if bar.observed_at <= stamp
            and (
                bar.observed_at.astimezone(IST).date() != stamp.astimezone(IST).date()
                or bar.observed_at in current
            )
        ]
        verified = replace(snapshot, candles=prefix, freshness="latest_completed", completed_at=end)
        self.agent.monitor_index(
            db,
            owner,
            config,
            runtime,
            index,
            windows,
            stamp,
            STEP,
            now,
            verified,
            allow_signals=slot_state == "timely",
            check_options=False,
            notify_regime=slot_state == "timely",
            replace_unavailable=recovered,
        )
        key = candle_key(stamp, index, "15m")
        dates = [bar.observed_at.astimezone(IST).date() for bar in prefix]
        calendars = db.scalars(
            select(ResearchSession).where(ResearchSession.day.between(min(dates), max(dates)))
        )
        payload = {
            "bars": evidence.inputs(db, index, prefix),
            "sessions": {row.day.isoformat(): row.windows for row in calendars},
            "config": config.model_dump(mode="json"),
            "due": end.isoformat(),
            "received_at": current[stamp].received_at.isoformat(),
            "receipts": receipt_runs(prefix),
            "state": slot_state,
            "revision": os.environ.get("GITHUB_SHA", "local"),
        }
        # ML is research only and uses the same approved-model path as the API.
        if slot_state == "timely":
            payload["ml"] = model_result(self.engine, db, self.market, owner, index, now, verified)
            if self.capture_quote and optional_capture:
                try:
                    quote = self.market.provider.quote(INDEX_KEYS[index])
                except ProviderError as error:
                    payload["diagnostic_quote"] = {"error": error.code}
                else:
                    payload["diagnostic_quote"] = {
                        **quote.model_dump(mode="json"),
                        "quality": quote_quality(quote, self.clock(), self.market.max_age),
                    }
        record(db, owner, "cloud-evidence", key, payload)

    def persist_completed(self, db, index, current):
        if not current:
            return
        key = INDEX_KEYS[index]
        instrument = db.scalar(select(Instrument.id).where(Instrument.provider_key == key))
        if instrument is None:
            # Bootstrap only the two researched cash indices.
            metadata = [
                item for item in self.market.provider.instruments() if item.provider_key == key
            ]
            if not metadata:
                raise ProviderError("instrument_unavailable")
            instrument = self.market.storage.sync(metadata, self.clock(), db=db)[key]
        persist_observations(
            db,
            [
                observation(
                    instrument,
                    "candle_15m",
                    stamp,
                    bar.received_at,
                    "completed",
                    bar.model_dump(mode="json", exclude={"received_at"}),
                    stamp.astimezone(UTC).isoformat(),
                )
                for stamp, bar in current.items()
            ],
            revise=True,
            promote_completed=True,
        )

    @staticmethod
    def reconcile_outcomes(db, owner, index, prefix, current, windows, due):
        endpoints = {due[stamp]: bar for stamp, bar in current.items()}
        for row in db.scalars(records(owner, "signal").where(AgentRecord.key.startswith(prefix))):
            payload = row.payload
            if payload["index"] != index:
                continue
            origin = datetime.fromisoformat(payload["candle"])
            end = (
                datetime.fromisoformat(payload["completed_at"])
                if payload.get("completed_at")
                else (origin + timedelta(minutes=MINUTES[payload["interval"]]))
            )
            close = Decimal(payload["close"])
            outcomes = dict(payload.get("minute_outcomes", {}))
            for minutes in (15, 45):
                endpoint = end + timedelta(minutes=minutes)
                bar = endpoints.get(endpoint)
                if (
                    str(minutes) in outcomes
                    or bar is None
                    or not any(start <= origin < end < endpoint <= stop for start, stop in windows)
                ):
                    continue
                # Require the intervening grid for native 15-minute signals.
                if payload["interval"] == "15m" and not all(
                    end + STEP * n in endpoints for n in range(1, minutes // 15 + 1)
                ):
                    continue
                delta = bar.close - close
                outcomes[str(minutes)] = {
                    "points": str(delta),
                    "direction": "up" if delta > 0 else "down" if delta < 0 else "flat",
                    "observed_at": bar.observed_at.isoformat(),
                    "evidence": evidence.inputs(db, index, [bar])[0],
                }
            horizons = dict(payload.get("outcomes", {}))
            if payload["interval"] == "1h":
                session_slots = next(
                    (
                        candle_slots([(start, stop)], STEP)
                        for start, stop in windows
                        if start <= origin < end <= stop
                    ),
                    {},
                )
                hourly_slots = next(
                    (
                        candle_slots([(start, stop)], timedelta(hours=1))
                        for start, stop in windows
                        if start <= origin < end <= stop
                    ),
                    {},
                )
                for horizon in payload.get("horizons", []):
                    target = origin + timedelta(hours=horizon)
                    endpoint = hourly_slots.get(target)
                    if str(horizon) in horizons or endpoint is None:
                        continue
                    required = [
                        stamp for stamp in session_slots.values() if end < stamp <= endpoint
                    ]
                    if not required or not all(stamp in endpoints for stamp in required):
                        continue
                    bars = [endpoints[stamp] for stamp in required]
                    delta = bars[-1].close - close
                    horizons[str(horizon)] = {
                        "points": str(delta),
                        "direction": "up" if delta > 0 else "down" if delta < 0 else "flat",
                        "observed_at": target.isoformat(),
                        "evidence": evidence.inputs(db, index, bars)[0],
                    }
            if outcomes != payload.get("minute_outcomes", {}) or horizons != payload.get(
                "outcomes", {}
            ):
                row.payload = {**payload, "minute_outcomes": outcomes, "outcomes": horizons}

    @staticmethod
    def close_report(db, owner, day, slots, known):
        cycles = db.scalars(
            records(owner, "cycle").where(AgentRecord.key.startswith(day.isoformat()))
        )
        summary = {**summarize(cycles), "research_coverage": research_counts(slots, known)}
        signals = list(db.scalars(
            records(owner, "signal").where(AgentRecord.key.startswith(day.isoformat()))
        ))
        summary["index_outcomes"] = {}
        for horizon in ("15", "45"):
            directions = {"up": 0, "down": 0, "flat": 0, "unavailable": 0}
            for candidate in signals:
                outcome = candidate.payload.get("minute_outcomes", {}).get(horizon, {})
                direction = outcome.get("direction", "unavailable")
                directions[direction] += 1
            summary["index_outcomes"][horizon] = directions
        report = db.scalar(records(owner, "report").where(AgentRecord.key == day.isoformat()))
        if report is None:
            record(db, owner, "report", day.isoformat(), summary)
        elif report.payload != summary:
            report.payload = summary


class CycleDeadline(BaseException):
    pass


def timed_out(*_):
    raise CycleDeadline


def report_failure(stage, category, **details):
    print(
        json.dumps({"status": "failed", "stage": stage, "category": category, **details}),
        file=sys.stderr,
    )
    return 1


def telegram_result(result):
    if result["status"] not in {"ok", "busy"}:
        return {**result, "stage": "telegram_delivery", "category": result["status"]}
    return result


def main():
    parser = argparse.ArgumentParser(description="Run one bounded scheduled research cycle.")
    parser.add_argument("--date", help="Reconcile a recent completed IST date.")
    parser.add_argument("--no-send", action="store_true", help="Skip Telegram network delivery.")
    parser.add_argument("--telegram-test", help="Deliver only the cloud test for this run ID.")
    args = parser.parse_args()
    today = datetime.now(IST).date()
    if args.date is not None:
        try:
            args.date = date.fromisoformat(args.date)
        except ValueError:
            return report_failure("settings_validation", "invalid_reconcile_date", fields=["date"])
        if not today - timedelta(days=6) <= args.date < today:
            return report_failure("settings_validation", "invalid_reconcile_date", fields=["date"])
    if args.telegram_test and (
        args.no_send or args.date or not args.telegram_test.isascii()
        or not args.telegram_test.isdecimal() or len(args.telegram_test) > 24
    ):
        parser.error("Use a numeric workflow run ID for a standalone Telegram test.")
    logging.getLogger("httpx").disabled = True
    logging.getLogger("httpcore").setLevel(logging.CRITICAL + 1)
    start = monotonic()
    previous_handler = signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(110)
    progress = Progress()
    try:
        settings = Settings()
        fields = []
        if not settings.cloud:
            fields.append("runtime_mode")
        if settings.market_provider != "upstox":
            fields.append("market_provider")
        if fields:
            return report_failure(progress.stage, "invalid_worker_settings", fields=fields)
        token = ""
        if not args.telegram_test:
            progress.stage = "upstox_provider_initialization"
            if settings.upstox_analytics_token:
                token = settings.upstox_analytics_token.get_secret_value()
            if not token.strip():
                return report_failure(
                    progress.stage, "token_missing", fields=["upstox_analytics_token"]
                )
            if any(not 33 <= ord(character) <= 126 for character in token):
                return report_failure(
                    progress.stage, "invalid_token_format", fields=["upstox_analytics_token"]
                )
        progress.stage = "database_connection"
        engine = build_engine(settings)
        try:
            with engine.connect() as connection:
                progress.stage = "schema_verification"
                if schema_state_on_connection(connection) != "ready":
                    return report_failure(progress.stage, "migration_required")
            if args.telegram_test:
                progress.stage = "telegram_delivery"
                result = telegram_result(
                    asyncio.run(deliver(engine, settings, test_id=args.telegram_test))
                )
            else:
                progress.stage = "upstox_provider_initialization"
                client = UpstoxClient(token)
                try:
                    provider = UpstoxProvider(client)
                    market = MarketService(
                        provider, MarketStorage(engine), settings.quote_max_age_seconds, cloud=True
                    )
                    result = ScheduledResearch(
                        engine, market, capture_quote=settings.cloud_capture_quote,
                        token_expires_on=settings.upstox_analytics_expires_on,
                    ).run(day_override=args.date, progress=progress)
                    remaining = min(32, 75 - (monotonic() - start))
                    if (
                        settings.stock_scanner_enabled and args.date is None
                        and result["status"] == "ok" and remaining >= 8
                    ):
                        try:
                            from app.scanner.service import scan as scan_stocks

                            result["scanner"] = scan_stocks(
                                engine, provider, settings, now=datetime.now(UTC), budget=remaining,
                                telegram=settings.telegram_enabled and not args.no_send,
                            )
                        except Exception as error:
                            result["scanner"] = {
                                "status": "failed", "category": type(error).__name__,
                            }
                finally:
                    client.close()
            if (
                not args.telegram_test and settings.telegram_enabled
                and not args.no_send and args.date is None
            ):
                progress.stage = "telegram_delivery"
                result["telegram"] = telegram_result(asyncio.run(deliver(engine, settings)))
        finally:
            engine.dispose()
        result["elapsed_seconds"] = round(monotonic() - start, 3)
        print(json.dumps(result))
        return int(
            result["status"] not in ({"ok"} if args.telegram_test else {"ok", "busy", "skipped"})
            or result.get("telegram", {}).get("status", "ok") not in {"ok", "busy"}
            or result.get("upstox_check", {}).get("category") in AUTH_ERRORS
        )
    except CycleDeadline:
        return report_failure("execution_deadline", "deadline_exceeded", during=progress.stage)
    except ValidationError as error:
        model = Settings if progress.stage == "settings_validation" else Configuration
        fields = sorted({
            item["loc"][0]
            for item in error.errors(include_input=False, include_context=False, include_url=False)
            if item["loc"] and item["loc"][0] in model.model_fields
        })
        return report_failure(progress.stage, "validation_failure", fields=fields)
    except DBAPIError as error:
        phase = "connection" if progress.stage == "database_connection" else progress.stage
        return report_failure(progress.stage, categorize(error, phase))
    except ProviderError as error:
        return report_failure(progress.stage, provider_category(error))
    except Exception as error:
        return report_failure(progress.stage, type(error).__name__)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous_handler)


if __name__ == "__main__":
    raise SystemExit(main())
