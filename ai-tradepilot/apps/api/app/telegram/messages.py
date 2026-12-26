from datetime import datetime, timedelta
from types import SimpleNamespace

from app.agent.service import records, status_view, summarize
from app.brokers.base import IST, MINUTES
from app.market_data.candles import candle_slots
from app.models import AgentRecord, AgentState, TelegramState
from app.paper.engine import DAILY_LOSS, MAX_ENTRIES, MAX_RISK, PaperEngine

LABELS = {"nifty": "NIFTY 50", "bank-nifty": "BANK NIFTY"}
COMMANDS = "/status /market /signals\n/balance /performance /risk\n/health /report /help"


def stamp(value):
    return value.astimezone(IST).strftime("%d %b %H:%M IST")


def market_text(agent, now, *, scheduled=False):
    if not agent or (not scheduled and (
        not agent.heartbeat or now - agent.heartbeat >= timedelta(seconds=90)
    )):
        return "NSE market snapshot unavailable (Agent heartbeat missing or stale)."
    runtime = agent.runtime
    lines = [f"NSE session: {runtime.get('session', 'unknown')}"]
    windows = [
        tuple(datetime.fromisoformat(stamp) for stamp in pair)
        for pair in runtime.get("nse_windows", [])
    ]
    interval = "15m" if scheduled else agent.config["interval"]
    step = timedelta(minutes=MINUTES[interval])
    expected = max(
        (end for end in candle_slots(windows, step).values() if end <= now), default=None
    )
    for index in LABELS if scheduled else agent.config["indexes"]:
        candle = runtime.get("candle_statuses", {}).get(index, {})
        close = candle.get("close")
        completed = candle.get("completed")
        label = LABELS[index]
        if close and completed:
            completion = datetime.fromisoformat(completed)
            freshness = candle.get("freshness", "unavailable").replace("_", " ")
            if expected and completion < expected:
                freshness = "delayed"
            elif completion.astimezone(IST).date() != now.astimezone(IST).date():
                freshness = f"prior session · {freshness}"
            lines.append(
                f"{label} · {interval} close {close} · "
                f"{stamp(completion)} · {freshness}"
            )
        else:
            lines.append(f"{label} · completed candle unavailable")
    return "\n".join(lines)


def signal_text(data):
    label = LABELS[data["index"]]
    return (
        f"{label} · {data['interval']} · {data['strategy']}\n"
        f"Candle start {stamp(datetime.fromisoformat(data['candle']))}\n"
        f"Index close {data['close']} · {data['direction']} research candidate\n"
        "Research only. Execution blocked."
    )


def report_text(record):
    if record is None:
        return "No completed daily research report."
    data = record.payload
    coverage = data.get("research_coverage")
    timing = (
        f"\nVerified slots {coverage['completed']}/{coverage['expected']} · "
        f"On time {coverage['on_time']} · Late {coverage['late']} · "
        f"Recovered {coverage['recovered']} · Missing {coverage['missed']}"
        if coverage else ""
    )
    outcomes = "".join(
        f"\n{minutes}m outcomes · up {counts['up']} · down {counts['down']} · "
        f"flat {counts['flat']} · unavailable {counts['unavailable']}"
        for minutes, counts in data.get("index_outcomes", {}).items()
    )
    return (
        f"NSE research report · {record.key}\n"
        f"Cycles {data['cycles']} · Available {data['available']}{timing}\n"
        f"Candidates {data['candidates']} · Abstentions {data['abstentions']}{outcomes}\n"
        "Index research only."
    )


def command_text(db, owner, command, now):
    def latest(kind, limit):
        return list(
            db.scalars(
                records(owner, kind)
                .order_by(AgentRecord.created_at.desc(), AgentRecord.id.desc())
                .limit(limit)
            )
        )

    # These services only read the account. The worker has no execution market.

    agent = db.get(AgentState, owner)
    if command in ("/start", "/help"):
        return f"AI TradePilot · private research bot\n{COMMANDS}"
    if command == "/market":
        return market_text(agent, now)
    if command == "/signals":
        signals = latest("signal", 3)
        return "\n\n".join(signal_text(row.payload) for row in signals) or "No research signals."
    if command == "/report":
        items = latest("report", 1)
        return report_text(items[0] if items else None)
    if command in ("/status", "/health"):
        status = status_view(agent, now)
        heartbeat = status.get("heartbeat")
        transport = ""
        if command == "/health":
            telegram = db.get(TelegramState, 1)
            poll = "degraded" if telegram and telegram.poll_error else "healthy"
            connectivity = poll if telegram and telegram.poll_ok else "waiting"
            transport = f"Telegram polling: {connectivity}\n"
        return (
            f"Research Agent: {status['state'].replace('_', ' ')}\n"
            f"Heartbeat: {stamp(heartbeat) if heartbeat else 'unavailable'}\n"
            f"Market stream: {status.get('stream', 'unavailable')}\n"
            f"{transport}Automatic execution disabled."
        )
    if command in ("/balance", "/risk", "/performance"):
        engine = PaperEngine(SimpleNamespace(depth_supported=False), clock=lambda: now)
        account = engine.account(db, owner)
        summary = engine.summary(db, account)
    if command == "/performance":
        result = summarize(latest("cycle", 1000))
        return (
            "Latest research cycles (up to 1,000)\n"
            f"Cycles {result['cycles']} · Available {result['available']}\n"
            f"Candidates {result['candidates']} · Abstentions {result['abstentions']}\n"
            f"Paper realized P&L ₹{summary.realized_pnl} · Charges ₹{summary.charges}\n"
            "Research outcomes describe index movement."
        )
    if command == "/balance":
        mark = f" · Mark {stamp(summary.mark_at)}" if summary.mark_at else ""
        return f"Paper cash ₹{summary.cash_balance}\nPaper equity ₹{summary.equity}{mark}"
    if command == "/risk":
        return (
            f"Paper risk · Kill switch {'active' if summary.killed else 'clear'}\n"
            f"Per-trade limit ₹{MAX_RISK} · Daily loss limit ₹{DAILY_LOSS}\n"
            f"Daily entry limit {MAX_ENTRIES} · Remaining risk ₹{summary.remaining_daily_risk}\n"
            "Automatic entries disabled · Execution depth unverified."
        )
    return f"Available read-only commands\n{COMMANDS}"
