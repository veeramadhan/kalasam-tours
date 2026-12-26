from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from app.agent.service import records
from app.brokers.base import IST
from app.equity.service import (
    QUOTE_AGE,
    STARTING,
    account_balance,
    alert,
    money,
    remaining_risk,
    snapshot,
)

ZERO = Decimal(0)


def risk_left(portfolio, now):
    if portfolio.get("unresolved") or portfolio.get("killed"):
        return ZERO
    position = portfolio.get("position")
    daily = Decimal(portfolio["daily_pnl"]) if portfolio["day"] == (
        now.astimezone(IST).date().isoformat()
    ) else ZERO
    return max(ZERO, remaining_risk(daily) - Decimal(position["risk"] if position else 0))


def mark_verified(position, now):
    stamp = position.get("quote_mark_at") if position else None
    return bool(stamp and timedelta(0) <= now - datetime.fromisoformat(stamp) <= QUOTE_AGE)


def periodic_update(db, owner, portfolio, now):
    position = portfolio["position"] or portfolio.get("unresolved")
    fresh = mark_verified(position, now)
    lines = ["15-minute equity portfolio update"]
    if position:
        lines.extend([
            f"{position['symbol']} · {position['qty']} shares · "
            f"{'exit unresolved' if portfolio.get('unresolved') else 'open'}",
            f"Entry ₹{position['entry']} · stop ₹{position['stop']} · target ₹{position['target']}",
        ])
        if fresh:
            basis = Decimal(portfolio["cash"]) + Decimal(position["cost"])
            unrealized = Decimal(account_balance(portfolio)) - basis
            lines.extend([f"Latest verified price ₹{position['mark']} · {position['mark_at']}",
                          f"Unrealized P&L ₹{money(unrealized)}"])
        else:
            lines.append("Fresh verified price and unrealized P&L unavailable")
    else:
        lines.extend(["Open position: none", "Unrealized P&L ₹0.00"])
    lines.extend([
        f"Realized P&L ₹{portfolio['realized']} · "
        f"remaining risk ₹{money(risk_left(portfolio, now))}",
        f"Portfolio balance ₹{account_balance(portfolio)}"
        + (" · last recorded valuation" if position and not fresh else ""),
    ])
    slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    alert(db, owner, f"update:{slot.isoformat()}", lines, now, True)


def trade_metrics(trades):
    pnls = [Decimal(t["pnl"]) for t in trades]
    gains = sum((p for p in pnls if p > 0), ZERO)
    losses = -sum((p for p in pnls if p < 0), ZERO)
    cumulative = peak = drawdown = ZERO
    for pnl in pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    fees = sum((Decimal(t["entry_fee"]) + Decimal(t["exit_fee"]) for t in trades), ZERO)
    return {"count": len(trades), "pnl": money(cumulative), "charges": money(fees),
            "win_rate": float(100 * sum(p > 0 for p in pnls) / len(pnls)) if pnls else None,
            "profit_factor": float(gains / losses) if losses else None,
            "max_drawdown": money(drawdown)}


def analytics(history):
    equity = peak = STARTING
    daily = defaultdict(lambda: ZERO)
    curve = []
    groups = defaultdict(list)
    for trade in history:
        entry = datetime.fromisoformat(trade["entry_at"]).astimezone(IST)
        exit_at = datetime.fromisoformat(trade["exit_at"]).astimezone(IST)
        pnl = Decimal(trade["pnl"])
        equity += pnl
        peak = max(peak, equity)
        daily[exit_at.date().isoformat()] += pnl
        curve.append({"at": trade["exit_at"], "equity": money(equity),
                      "drawdown": money(peak - equity)})
        minutes = (exit_at - entry).total_seconds() / 60
        buckets = {
            "stock": trade["symbol"], "entry_strategy": trade["entry_reason"],
            "holding_duration": ("<15 min" if minutes < 15
                                 else "15–59 min" if minutes < 60 else "60+ min"),
            "entry_hour_ist": entry.strftime("%H:00"),
            "market_regime": trade.get("market_regime", "unverified"),
        }
        for dimension, bucket in buckets.items():
            groups[dimension, bucket].append(trade)
    daily_returns = []
    opening = STARTING
    for day, pnl in sorted(daily.items()):
        daily_returns.append({"date": day, "pnl": money(pnl),
                              "return_pct": float(100 * pnl / opening) if opening else None})
        opening += pnl
    return {"performance": trade_metrics(history), "equity_curve": curve,
            "daily_returns": daily_returns,
            "breakdown": [{"dimension": dimension, "bucket": bucket, **trade_metrics(group)}
                          for (dimension, bucket), group in sorted(groups.items())]}


def dashboard(db, owner, now):
    portfolio = snapshot(db, owner)
    history = sorted((row.payload for row in db.scalars(records(owner, "eq-paper-trade"))),
                     key=lambda row: datetime.fromisoformat(row["exit_at"]))
    heartbeat = portfolio.get("heartbeat")
    position = portfolio["position"] or portfolio.get("unresolved")
    return {**portfolio, **analytics(history), "trades": list(reversed(history)),
            "remaining_risk": money(risk_left(portfolio, now)),
            "mark_verified": mark_verified(position, now),
            "worker_recent": bool(heartbeat and timedelta(0) <= now - datetime.fromisoformat(
                heartbeat) <= timedelta(seconds=45))}
