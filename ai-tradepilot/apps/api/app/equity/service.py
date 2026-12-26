from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from re import fullmatch
from time import monotonic
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent.service import record, records
from app.brokers.base import IST, ProviderError
from app.intelligence import evidence
from app.market_data.candles import candle_slots
from app.models import AgentRecord, AgentState, User
from app.scanner.service import STEP, last_scan, load, put
from app.telegram.outbox import enqueue

STARTING = Decimal("10000")
TRADE_RISK = Decimal("100")
DAILY_LIMIT = Decimal("200")
SLIPPAGE = Decimal("0.0005")
FEE_RATE = Decimal("0.001")
PAISE = Decimal("0.01")
LOCK = 870120
FRESHNESS = timedelta(minutes=2)
MONITOR_STEP = timedelta(minutes=5)
QUOTE_AGE = timedelta(seconds=30)
EQUITY_MODE = "equity_paper"

CAS_FIRST_DAY = date(2026, 8, 3)
CAS_REVISED_DAY = date(2026, 12, 7)


def continuous_session_end(end):
    local_end = end.astimezone(IST)
    if local_end.date() < CAS_FIRST_DAY:
        return end
    # The exchange-wide calendar does not identify CAS-eligible securities.
    # NSE/CMTR/74466 and NSE/CMTR/77355 specify the continuous-market cutoffs.
    cutoff = time(15, 15) if local_end.date() < CAS_REVISED_DAY else time(15, 30)
    return min(end, datetime.combine(local_end.date(), cutoff, IST))


def equity_windows(windows):
    continuous = [(start, continuous_session_end(end)) for start, end in windows]
    return [(start, end) for start, end in continuous if start < end]


def money(value, rounding=ROUND_FLOOR):
    return str(value.quantize(PAISE, rounding=rounding))


def fill(price, buying):
    rounding = ROUND_CEILING if buying else ROUND_FLOOR
    return Decimal(money(price * (1 + SLIPPAGE if buying else 1 - SLIPPAGE), rounding))


def charge(value):
    return Decimal(money(value * FEE_RATE, ROUND_CEILING))


def remaining_risk(daily):
    return max(Decimal(0), DAILY_LIMIT + min(daily, Decimal(0)))


def entry_size(cash, remaining_risk, price, stop):
    entry, exit_estimate = fill(price, True), fill(stop, False)
    if not 0 < exit_estimate < entry:
        return 0, entry, Decimal(0)
    budget = min(TRADE_RISK, remaining_risk)
    quantity = min(int(cash // entry), int(budget // (entry - exit_estimate))) if budget > 0 else 0
    while quantity:
        gross = entry * quantity
        risk = gross - exit_estimate * quantity + charge(gross) + charge(exit_estimate * quantity)
        if gross + charge(gross) <= cash and risk <= budget:
            return quantity, entry, risk
        quantity -= 1
    return 0, entry, Decimal(0)


def locked(db, *, wait=False):
    if wait:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK})
        return True
    return db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK})


def kill_active(db, owner):
    event = db.scalar(records(owner, "eq-paper-control").order_by(
        AgentRecord.created_at.desc(), AgentRecord.id.desc(),
    ).limit(1))
    return bool(event and event.payload["active"])


def set_kill(db, owner, active):
    locked(db, wait=True)
    record(db, owner, "eq-paper-control", uuid4().hex, {"active": active})


def state(db, owner):
    row = load(db, owner, "eq-paper-state", "portfolio")
    return dict(row.payload) if row else {
        "cash": money(STARTING), "realized": "0.00", "daily_pnl": "0.00",
        "entries": 0, "day": None, "position": None, "last_event_cutoff": None,
    }


def snapshot(db, owner):
    portfolio = state(db, owner)
    trades = db.scalars(records(owner, "eq-paper-trade").order_by(
        AgentRecord.created_at.desc(), AgentRecord.id.desc(),
    ).limit(50))
    position = portfolio["position"] or portfolio.get("unresolved")
    invested, unrealized = Decimal(0), Decimal(0)
    if position:
        invested = Decimal(position["cost"])
        mark = fill(Decimal(position["mark"]), False) * position["qty"]
        unrealized = mark - charge(mark) - invested
    cash = Decimal(portfolio["cash"])
    return {
        **portfolio, "killed": kill_active(db, owner),
        "invested": money(invested), "unrealized": money(unrealized),
        "balance": money(cash + invested + unrealized),
        "trades": [trade.payload for trade in trades],
    }


def account_balance(portfolio):
    cash = Decimal(portfolio["cash"])
    position = portfolio.get("position") or portfolio.get("unresolved")
    if not position:
        return money(cash)
    marked = fill(Decimal(position["mark"]), False) * position["qty"]
    return money(cash + marked - charge(marked))


def alert(db, owner, key, lines, now, telegram):
    if telegram:
        enqueue(db, owner, f"equity:{key}", "stock_equity",
                "Simulated NSE equity · verified quote execution\n" + "\n".join(lines),
                now, expires=now + timedelta(hours=2))


def exit_reason(close, position, daily, killed, at_close):
    if killed:
        return "kill_switch"
    if close <= Decimal(position["stop"]):
        return "stop_loss"
    if close >= Decimal(position["target"]):
        return "target"
    if at_close:
        return "session_close"
    gross = fill(close, False) * position["qty"]
    if daily + gross - charge(gross) - Decimal(position["cost"]) <= -DAILY_LIMIT:
        return "daily_loss_threshold"
    return None


def initialize_agent(db, owner, now):
    locked(db, wait=True)
    agent = db.get(AgentState, owner, with_for_update=True)
    if agent is None:
        db.add(AgentState(user_id=owner, mode=EQUITY_MODE, config={}, runtime={}, heartbeat=now))
    elif agent.mode != EQUITY_MODE:
        raise ValueError("Existing agent belongs to another execution mode.")


def candidate(row, cutoff, cash, daily, provider, clock, observe=None):
    signal = row["signal"]
    try:
        reference, stop, target, low, high = map(Decimal, map(str, (
            signal["reference_price"], signal["stop_loss"], signal["target"], *signal["entry_zone"],
        )))
        expiry = datetime.fromisoformat(signal["expiry"])
        timestamp = datetime.fromisoformat(signal["timestamp"])
        if expiry.utcoffset() is None or timestamp != cutoff:
            return None, "signal_timestamp_unverified"
        if not all(value.is_finite() for value in (reference, stop, target, low, high)):
            return None, "signal_levels_invalid"
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None, "signal_reference_or_levels_missing"
    now = clock()
    if not cutoff <= now < min(expiry, cutoff + FRESHNESS):
        return None, "signal_stale"
    if not 0 < stop < reference < target or not 0 < low <= reference <= high:
        return None, "signal_levels_invalid"
    try:
        quote = provider.quote(row["key"])
    except ProviderError as error:
        return None, "quote_" + error.code
    now = clock()
    if (quote.instrument_key != row["key"] or quote.observed_at is None
            or not cutoff < quote.observed_at <= quote.received_at
            or quote.received_at > now + timedelta(seconds=2)):
        return None, "quote_stale_or_unverified"
    now = max(now, quote.received_at)
    if now >= min(expiry, cutoff + FRESHNESS):
        return None, "signal_stale"
    if now - quote.observed_at > QUOTE_AGE:
        return None, "quote_stale_or_unverified"
    if observe:
        observe(row["key"], quote, now)
    price = quote.price
    if not stop < price < target or not low <= price <= high:
        return None, "quote_outside_entry_zone"
    qty, entry, risk = entry_size(cash, remaining_risk(daily), price, stop)
    if not qty:
        return None, "cash_or_planned_risk_limit"
    if entry > high or entry >= target:
        return None, "modeled_fill_outside_entry_zone"
    gross = entry * qty
    fee = charge(gross)
    return {
        "simulated": True, "instrument": row["key"], "symbol": row["symbol"], "qty": qty,
        "entry": money(entry), "entry_at": now.isoformat(), "signal_cutoff": cutoff.isoformat(),
        "entry_reason": signal["strategy"], "reference_price": str(reference),
        "observed_price": str(price), "observed_at": quote.observed_at.isoformat(),
        "entry_fee": money(fee), "cost": money(gross + fee), "risk": money(risk),
        "stop": str(stop), "target": str(target), "mark": str(price),
        "mark_at": quote.observed_at.isoformat(),
        "quote_mark_at": quote.observed_at.isoformat(),
    }, None


def enter(scan, cash, daily, cutoff, provider, clock, reject, decide=None, observe=None):
    cutoff = cutoff.astimezone(UTC)
    if not scan or scan.key != cutoff.isoformat() or scan.payload["universe"] != "nifty50":
        return None
    if (scan.payload["scanned"] != 50 or scan.payload["total"] != 50
            or scan.payload["benchmark_error"]):
        reject("NIFTY 50", "scan_coverage_unverified")
        if decide:
            for row in scan.payload["stocks"]:
                if row.get("signal"):
                    decide(row["key"], "rejected", "scan_coverage_unverified")
        return None
    selected = None
    for row in scan.payload["stocks"]:
        signal = row.get("signal")
        if not signal:
            continue
        key = row["key"]
        if selected:
            decide(key, "skipped", "higher_ranked_candidate_selected")
            continue
        reason = None
        if signal.get("direction") != "bullish":
            reason = "long_only"
        elif row["status"] != "ready":
            reason = "scanner_row_unverified"
        elif not fullmatch(r"NSE_EQ\|INE[A-Z0-9]{9}", key):
            reason = "not_eligible_nse_equity"
        if reason:
            if decide:
                decide(key, "skipped", reason)
            continue
        position, reason = candidate(row, cutoff, cash, daily, provider, clock, observe)
        if position:
            if not decide:
                return position
            selected = position
        else:
            reject(row["symbol"], reason)
            if decide:
                decide(key, "expired" if reason == "signal_stale" else "rejected", reason)
    return selected


def cycle(engine, provider, *, now, activated_at=None, telegram=False,
          capture_intelligence=False):
    started = monotonic()
    day = now.astimezone(IST).date()
    day_key = day.isoformat()
    with Session(engine) as db, db.begin():
        if not locked(db):
            return "busy"
        owners = list(db.scalars(select(User.id).limit(2)))
        if len(owners) != 1:
            return "owner_unverified"
        owner = owners[0]
        agent = db.get(AgentState, owner)
        if not agent or agent.mode != EQUITY_MODE:
            activated_at = None
        portfolio = state(db, owner)
        result = "prior_exit_unresolved"
        windows = []
        if not portfolio.get("unresolved"):
            position = portfolio["position"]
            if position and now >= continuous_session_end(
                datetime.fromisoformat(position["session_end"])
            ):
                portfolio.update(unresolved=position, position=None)
                alert(db, owner, f"unresolved:{position['entry_at']}", [
                    f"{position['symbol']} · session exit price unverified · capital held",
                    f"Daily realized P&L ₹{portfolio['daily_pnl']}",
                ], now, telegram)
            else:
                if portfolio["day"] != day_key:
                    portfolio.update(day=day_key, daily_pnl="0.00", entries=0)
                try:
                    windows = sorted(provider.session_windows(now, "NSE"))
                    if any(
                        start >= end or end.astimezone(IST).date() != day
                        or (index and start < windows[index - 1][1])
                        for index, (start, end) in enumerate(windows)
                    ):
                        raise ProviderError("calendar_unverified")
                    result = advance(db, owner, provider, portfolio, equity_windows(windows), day,
                                     now, started, activated_at, telegram,
                                     capture_intelligence=capture_intelligence)
                except ProviderError as failure:
                    result = failure.code
        if capture_intelligence and result not in {
            "entered", "exited", "no_entry", "entry_already_recorded", "monitoring", "paused",
        }:
            scan_row = last_scan(db, owner)
            if scan_row:
                stamp = datetime.fromisoformat(scan_row.key)
                if stamp.astimezone(IST).date() == day and stamp <= now < stamp + FRESHNESS:
                    for row in scan_row.payload["stocks"]:
                        if row.get("signal"):
                            evidence.decision(db, owner, row["key"], stamp, "skipped", result, now)
        slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0).isoformat()
        if (telegram and portfolio.get("last_update_slot") != slot
                and any(start <= now < end for start, end in windows)):
            from app.equity.reporting import periodic_update

            periodic_update(db, owner, dict(portfolio, killed=kill_active(db, owner)),
                            now + timedelta(seconds=monotonic() - started))
            portfolio["last_update_slot"] = slot
        portfolio["status"] = result
        portfolio["heartbeat"] = now.isoformat()
        put(db, owner, "eq-paper-state", "portfolio", portfolio)
        return result


def verified_exit_quote(quote, position, window, now):
    observed = quote.observed_at
    start, end = window
    previous = datetime.fromisoformat(position.get("quote_mark_at", position["entry_at"]))
    return (
        quote.instrument_key == position["instrument"] and observed is not None
        and start <= observed <= now and observed < end and previous < observed
        and observed <= quote.received_at <= now + timedelta(seconds=2)
        and max(now, quote.received_at) < end
        and max(now, quote.received_at) - observed <= QUOTE_AGE
        and quote.price.is_finite() and quote.price > 0
    )


def monitor_position(db, owner, provider, portfolio, position, window, now, started,
                     killed, telegram):
    quote = provider.quote(position["instrument"])
    current = now + timedelta(seconds=monotonic() - started)
    end = window[1]
    if not verified_exit_quote(quote, position, window, current):
        return "exit_quote_stale_or_unverified"
    current = max(current, quote.received_at)
    stale_square_off_mark = current >= end - MONITOR_STEP > quote.observed_at
    stamp = quote.observed_at.astimezone(UTC).isoformat()
    position = dict(position, mark=str(quote.price), mark_at=stamp, quote_mark_at=stamp)
    portfolio["position"] = position
    daily = Decimal(portfolio["daily_pnl"])
    reason = exit_reason(quote.price, position, daily, killed,
                         current >= end - MONITOR_STEP and not stale_square_off_mark)
    if not reason:
        return "monitoring"
    price = fill(quote.price, False)
    if price <= 0:
        return "exit_price_unverified"
    proceeds = price * position["qty"]
    fee = charge(proceeds)
    pnl = proceeds - fee - Decimal(position["cost"])
    trade = dict(position, exit=money(price), exit_at=current.astimezone(UTC).isoformat(),
                 exit_observed_at=stamp, exit_reason=reason, exit_fee=money(fee), pnl=money(pnl))
    if not record(db, owner, "eq-paper-trade", position["entry_at"], trade):
        return "duplicate_exit_blocked"
    daily += pnl
    portfolio.update(position=None, cash=money(Decimal(portfolio["cash"]) + proceeds - fee),
                     daily_pnl=money(daily), last_event_cutoff=trade["exit_at"],
                     realized=money(Decimal(portfolio["realized"]) + pnl))
    alert(db, owner, f"exit:{position['entry_at']}", [
        f"{position['symbol']} · SELL {position['qty']} at ₹{money(price)} · {reason}",
        f"Verified quote ₹{quote.price} · {stamp}",
        f"Trade P&L ₹{money(pnl)} · charges ₹{money(Decimal(position['entry_fee']) + fee)}",
        f"Realized P&L ₹{portfolio['realized']} · balance ₹{account_balance(portfolio)}",
    ], current, telegram)
    return "exited"


def advance(db, owner, provider, portfolio, windows, day, now, started, activated_at, telegram,
            *, capture_intelligence=False):
    position = portfolio["position"]
    killed = kill_active(db, owner)
    clock_now = now + timedelta(seconds=monotonic() - started)
    if position:
        window = next(((start, end) for start, end in windows if start <= clock_now < end), None)
        if not window or datetime.fromisoformat(position["entry_at"]) < window[0]:
            return "exit_session_unverified"
        return monitor_position(db, owner, provider, portfolio, position, window,
                                now, started, killed, telegram)
    completed = [(stamp, end) for stamp, end in candle_slots(windows, MONITOR_STEP).items()
                 if stamp.astimezone(IST).date() == day and end <= now]
    if not completed:
        return "waiting"
    candle_start, due = completed[-1]
    cutoff = due.astimezone(UTC).isoformat()
    session_end = next(end for start, end in windows if start <= candle_start < end)
    final = session_end == max(end for _, end in windows)
    cash, daily = Decimal(portfolio["cash"]), Decimal(portfolio["daily_pnl"])
    effective_now = now + timedelta(seconds=monotonic() - started)
    if final and due == session_end and portfolio["position"] is None:
        report_key = day.isoformat()
        if record(db, owner, "eq-paper-report", report_key, {"daily_pnl": money(daily)}):
            lines = [
                f"Session close · daily P&L ₹{money(daily)} · {portfolio['entries']} entries",
            ]
            alert(db, owner, f"close:{report_key}", lines, effective_now, telegram)
        return "closed"
    guard = next((reason for blocked, reason in (
        (activated_at is None, "automatic_entries_inactive"),
        (activated_at is not None and due <= activated_at, "before_activation"),
        (killed, "kill_switch"),
        ((portfolio["last_event_cutoff"] or "") >= cutoff, "cutoff_already_used"),
        (portfolio["entries"] >= 3, "daily_entry_limit"),
        (daily <= -DAILY_LIMIT, "daily_loss_threshold"),
        (session_end - due <= STEP, "entry_window_closed"),
        (effective_now - due > FRESHNESS, "signal_stale"),
    ) if blocked), None)
    scanner_slot = due in candle_slots(windows, STEP).values()
    if guard:
        if capture_intelligence and scanner_slot:
            scan_row = last_scan(db, owner)
            if scan_row and scan_row.key == cutoff:
                for row in scan_row.payload["stocks"]:
                    if row.get("signal"):
                        evidence.decision(db, owner, row["key"], due,
                                          "expired" if guard == "signal_stale" else "skipped",
                                          guard, effective_now)
        return "paused" if killed else "monitoring"
    if not scanner_slot:
        return "monitoring"

    def clock():
        return now + timedelta(seconds=monotonic() - started)

    def reject(symbol, reason):
        alert_key = f"{cutoff}:{symbol}:{reason}"
        if record(db, owner, "eq-paper-reject", alert_key, {
            "symbol": symbol, "cutoff": cutoff, "reason": reason,
        }):
            row = next((item for item in (scan_row.payload["stocks"] if scan_row else [])
                        if item["symbol"] == symbol), {})
            signal = row.get("signal") or {}
            alert(db, owner, f"reject:{alert_key}", [
                f"{symbol} · BUY rejected · {reason}",
                "Quantity 0 · entry not executed · charges ₹0.00",
                f"Signal ref ₹{signal.get('reference_price', 'unavailable')} · "
                f"stop ₹{signal.get('stop_loss', 'unavailable')} · "
                f"target ₹{signal.get('target', 'unavailable')}",
                f"Realized P&L ₹{portfolio['realized']} · daily ₹{portfolio['daily_pnl']}",
                f"Remaining cash ₹{portfolio['cash']} · balance ₹{account_balance(portfolio)}",
            ], clock(), telegram)

    def decide(key, status, reason):
        evidence.decision(db, owner, key, due, status, reason, clock(),
                          attempt=status in {"rejected", "expired"})

    def observe(key, quote, received):
        evidence.capture_quote(db, owner, key, due, quote, "execution", now=received)

    scan_row = last_scan(db, owner)
    position = enter(scan_row, cash, daily, due, provider, clock, reject,
                     decide if capture_intelligence else None,
                     observe if capture_intelligence else None)
    if not position:
        return "no_entry"
    position["session_end"] = session_end.isoformat()
    benchmark = scan_row.payload.get("benchmark_change_pct")
    change = Decimal(str(benchmark)) if benchmark is not None else None
    position["market_regime"] = (
        "unverified" if change is None else "up" if change >= Decimal("0.1")
        else "down" if change <= Decimal("-0.1") else "range"
    )
    if not record(db, owner, "eq-paper-entry", cutoff, position):
        return "entry_already_recorded"
    if capture_intelligence:
        evidence.decision(db, owner, position["instrument"], due, "accepted",
                          "paper_entry_recorded", clock(), position=position)
    portfolio.update(position=position, cash=money(cash - Decimal(position["cost"])),
                     entries=portfolio["entries"] + 1, last_event_cutoff=cutoff)
    alert(db, owner, f"entry:{cutoff}",
          [f"{position['symbol']} · BUY {position['qty']} at ₹{position['entry']}",
           f"Stop ₹{position['stop']} · target ₹{position['target']}",
           f"Entry charges ₹{position['entry_fee']} · planned risk ₹{position['risk']}",
           f"Realized P&L ₹{portfolio['realized']} · daily ₹{portfolio['daily_pnl']}",
           f"Remaining cash ₹{portfolio['cash']} · balance ₹{account_balance(portfolio)}"],
          clock(), telegram)
    return "entered"
