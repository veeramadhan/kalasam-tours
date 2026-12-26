from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from statistics import mean, stdev

from app.paper.engine import money
from app.research.strategies import signal

D = Decimal
ZERO = D(0)
CENT = D(".01")
UNIT = D(".000001")
YEAR = D(252).sqrt()


@dataclass(frozen=True)
class Position:
    at: str
    price: Decimal
    qty: Decimal
    stop: Decimal
    target: Decimal | None
    cost: Decimal
    fee: Decimal
    regime: str


def simulate(sessions, config, checkpoint, *, include_ledger=True, entry_filter=None):
    cash = peak = config.capital
    drawdown = ZERO
    trades = []
    equity = []
    risk_rejections = Counter()
    params = config.parameters
    slip = D(config.slippage_bps) / 10000
    variable = D(config.charges_bps) / 10000

    def fee(price, qty):
        return (config.brokerage + price * qty * variable).quantize(CENT, rounding=ROUND_CEILING)

    def enter(bar, atr, budget, regime):
        price = bar.open * (1 + slip)
        stop = price - atr * params.stop_atr
        stop_model = stop * (1 - slip)
        if not 0 < stop < bar.open or atr <= 0:
            return "invalid_stop"
        fixed = 2 * config.brokerage + 3 * CENT
        if cash <= 2 * config.brokerage + 3 * CENT:
            return "buying_power"
        if budget <= fixed:
            return "risk_budget"
        qty_risk = (budget - fixed) / (price - stop_model + (price + stop_model) * variable)
        qty_cash = (cash - 2 * config.brokerage - 3 * CENT) / (price * (1 + variable))
        qty = min(qty_risk, qty_cash).quantize(UNIT, rounding=ROUND_FLOOR)
        if qty <= 0:
            return "buying_power" if qty_cash <= qty_risk else "risk_budget"
        charge = fee(price, qty)
        cost = money(price * qty) + charge
        planned = cost - money(stop_model * qty) + fee(stop_model, qty)
        if cost > cash:
            return "buying_power"
        if planned > budget:
            return "risk_budget"
        target = price + (price - stop) * params.target_r if params.target_r is not None else None
        return Position(bar.observed_at.isoformat(), price, qty, stop, target, cost, charge, regime)

    def track(value):
        nonlocal peak, drawdown
        peak = max(peak, value)
        drawdown = max(drawdown, peak - value)
        return peak - value

    for day, bars, indicators in sessions:
        checkpoint()
        opening = cash
        entries = 0
        position = pending = exit_next = None
        daily_block = False
        for i, bar in enumerate(bars):
            last = i == len(bars) - 1
            if pending and not last:
                if daily_block or entries >= config.max_entries:
                    risk_rejections["daily_loss" if daily_block else "daily_entries"] += 1
                else:
                    budget = min(config.trade_risk, config.daily_loss - max(ZERO, opening - cash))
                    candidate = enter(bar, pending[0], budget, pending[1])
                    if isinstance(candidate, str):
                        risk_rejections[candidate] += 1
                    else:
                        position = candidate
                        cash -= position.cost
                        entries += 1
            pending = None
            if position:
                level = reason = None
                if bar.open <= position.stop:
                    level, reason = bar.open, "stop_gap"
                elif exit_next:
                    level, reason = bar.open, exit_next
                elif position.target is not None and bar.open >= position.target:
                    level, reason = position.target, "target"
                elif bar.low <= position.stop:
                    level, reason = position.stop, "stop"
                elif position.target is not None and bar.high >= position.target:
                    level, reason = position.target, "target"
                elif last:
                    level, reason = bar.close, "session_close"
                if reason:
                    price = level * (1 - slip)
                    charge = fee(price, position.qty)
                    consideration = money(price * position.qty)
                    cash += consideration - charge
                    gross = consideration - money(position.qty * position.price)
                    trades.append(
                        {
                            "day": day.isoformat(),
                            "entry_at": position.at,
                            "exit_bar_at": bar.observed_at.isoformat(),
                            "reason": reason,
                            "entry_price": position.price,
                            "exit_price": price,
                            "units": position.qty,
                            "gross": gross,
                            "charges": charge + position.fee,
                            "net": gross - charge - position.fee,
                            "regime": position.regime,
                        }
                    )
                    position = exit_next = None
            value = cash + (money(bar.close * position.qty) if position else ZERO)
            track(value)
            if opening - value >= config.daily_loss:
                daily_block = True
                if position:
                    exit_next = "daily_loss"
            if i == 0 or last:
                continue
            now = indicators[i]
            buy, leave = signal(
                config.strategy, bar, bars[i - 1], now, indicators[i - 1], params.rsi_threshold
            )
            if position and leave and exit_next is None:
                exit_next = "rule_exit"
            elif not position and buy and now["atr"] is not None:
                if entry_filter is not None and not entry_filter(bar.observed_at):
                    risk_rejections["model_filter"] += 1
                    continue
                long_ema = now["ema"][50]
                regime = (
                    "warming_up"
                    if long_ema is None
                    else "above_ema50"
                    if bar.close > long_ema
                    else "at_or_below_ema50"
                )
                pending = (now["atr"], regime)
        equity.append(
            {"day": day.isoformat(), "equity": money(cash), "drawdown": money(track(cash))}
        )

    result = metrics(config.capital, cash, trades, equity, drawdown)
    result["risk_rejections"] = dict(risk_rejections)
    result["regimes"] = {
        regime: {"trades": len(rows), "net": sum((row["net"] for row in rows), ZERO)}
        for regime in sorted({row["regime"] for row in trades})
        if (rows := [row for row in trades if row["regime"] == regime])
    }
    if include_ledger:
        result["trades"] = trades
        result["equity"] = equity
    return result


def metrics(capital, final, trades, equity, drawdown):
    net = [row["net"] for row in trades]
    winners, losers = [n for n in net if n > 0], [n for n in net if n < 0]
    streak = longest = 0
    for value in net:
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    daily, monthly = [], {}
    previous = capital
    for point in equity:
        value = point["equity"]
        month = point["day"][:7]
        row = monthly.setdefault(month, {"month": month, "opening": previous})
        row["ending"] = value
        daily.append(
            {"day": point["day"], "return": (value / previous - 1) if previous > 0 else None}
        )
        previous = value
    returns = [row["return"] for row in daily if row["return"] is not None]
    sharpe = sortino = None
    if len(returns) >= 20 and len(returns) == len(daily):
        sd = stdev(returns)
        downside = (sum(min(ZERO, value) ** 2 for value in returns) / len(returns)).sqrt()
        sharpe = mean(returns) / sd * YEAR if sd > 0 else None
        sortino = mean(returns) / downside * YEAR if downside > 0 else None
    for row in monthly.values():
        row["return"] = row["ending"] / row["opening"] - 1 if row["opening"] > 0 else None
    return {
        "initial_capital": money(capital),
        "final_capital": money(final),
        "gross_pnl": sum((row["gross"] for row in trades), ZERO),
        "net_pnl": money(final - capital),
        "return": final / capital - 1,
        "total_trades": len(net),
        "wins": len(winners),
        "losses": len(losers),
        "win_rate": D(len(winners)) / len(net) if net else None,
        "average_win": mean(winners) if winners else None,
        "average_loss": mean(losers) if losers else None,
        "profit_factor": -sum(winners) / sum(losers) if losers else None,
        "expectancy": mean(net) if net else None,
        "max_drawdown": money(drawdown),
        "sharpe": sharpe,
        "sortino": sortino,
        "charges": sum((row["charges"] for row in trades), ZERO),
        "consecutive_losses": longest,
        "daily": daily,
        "monthly": list(monthly.values()),
    }
