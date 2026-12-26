from decimal import Decimal
from itertools import groupby
from statistics import median
from typing import NamedTuple

from app.brokers.base import IST, Candle
from app.research.indicators import features

D = Decimal


class Measurement(NamedTuple):
    bar: Candle
    indicators: dict
    change: Decimal
    relative_volume: Decimal | None
    turnover: Decimal | None


def measure(bars):
    if len(bars) < 200:
        return None
    sessions = [(day, list(group)) for day, group in groupby(
        bars, lambda bar: bar.observed_at.astimezone(IST).date()
    )]
    for _, _, rows in features(sessions, opening_bars=2):
        indicators = rows[-1]
    bar = bars[-1]
    recent_volume = [
        D(item.volume) for item in bars[:-1]
        if item.observed_at.astimezone(IST).time() == bar.observed_at.astimezone(IST).time()
        and item.volume
    ]
    relative_volume = (
        D(bar.volume) / median(recent_volume) if bar.volume is not None and recent_volume else None
    )
    return Measurement(
        bar, indicators, (bar.close / bars[-5].close - 1) * 100,
        relative_volume, bar.close * bar.volume if bar.volume is not None else None,
    )


def rank(measurement, benchmark, sector, spread, config):
    bar, indicators, change, volume, turnover = measurement
    ema, atr, rsi = (indicators[field] for field in ("ema", "atr", "rsi"))
    result = {"classification": "neutral", "score": 0, "components": {}, "signal": None}
    evidence = {
        "ema": {str(period): float(ema[period]) for period in (9, 20, 50, 200)},
        "rsi": rsi, "macd": indicators["macd"], "macd_signal": indicators["macd_signal"],
        "vwap": indicators["vwap"], "atr": atr, "relative_volume": volume,
        "support": indicators["support"], "resistance": indicators["resistance"],
        "relative_strength_pct": change - benchmark if benchmark is not None else None,
        "sector_change_pct": sector, "spread_bps": spread, "turnover": turnover,
        "change_pct": change,
    }
    result["evidence"] = {
        key: round(float(value), 5) if isinstance(value, D) else value
        for key, value in evidence.items()
    }
    if not atr or rsi is None or benchmark is None:
        result["classification"] = "insufficient_data"
        return result
    bullish = bar.close > ema[20] > ema[50] and ema[9] > ema[20]
    bearish = bar.close < ema[20] < ema[50] and ema[9] < ema[20]
    if not (bullish or bearish):
        return result
    direction = 1 if bullish else -1
    levels = indicators["resistance" if bullish else "support"]
    breakout = levels is not None and direction * (bar.close - levels) > 0
    momentum = indicators["macd_histogram"]
    stop = bar.close - direction * atr
    target = bar.close + direction * atr * D("2.5")
    liquid = (
        spread is not None and spread <= config.max_spread_bps
        and turnover is not None and turnover >= config.min_turnover
    )
    components = {
        "trend": 15 + 10 * (direction * (ema[50] - ema[200]) > 0),
        "momentum": 10 * (direction * (rsi - 50) >= 5)
        + 5 * (momentum is not None and direction * momentum > 0),
        "volume": 15 * (volume is not None and volume >= D("1.2")),
        "relative_strength": 15 * (direction * (change - benchmark) > 0),
        "market_regime": 5 * (direction * benchmark > 0),
        "sector": 5 * (sector is not None and direction * sector > 0),
        "liquidity": 10 * liquid,
        "risk_reward": 5 * (atr / bar.close <= D("0.04")) + 5 * breakout,
    }
    score = sum(components.values())
    classification = "bullish" if bullish else "bearish"
    result.update(classification=classification, score=score, components=components)
    if (
        liquid and score >= config.threshold and atr / bar.close <= D("0.04")
        and min(stop, target) > 0
    ):
        zone = [bar.close - atr / 10, bar.close + atr / 10]
        result["signal"] = {
            "direction": classification, "strategy": "breakout" if breakout else "ema-trend",
            "entry_zone": [round(float(value), 4) for value in zone],
            "stop_loss": round(float(stop), 4), "target": round(float(target), 4),
            "risk_reward": round(float((target - (bar.close + direction * atr / 10))
                                       / ((bar.close + direction * atr / 10) - stop)), 3),
            "invalidation": "Stop breached on a subsequent completed candle or expiry reached.",
        }
    return result
