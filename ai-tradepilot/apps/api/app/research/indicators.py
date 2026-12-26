from collections import deque
from decimal import Decimal
from statistics import mean

D = Decimal
EMA_PERIODS = (9, 12, 20, 26, 50, 200)


class Average:
    def __init__(self, period, alpha=None):
        self.period = period
        self.alpha = alpha if alpha is not None else D(2) / (period + 1)
        self.seed = []
        self.value = None

    def update(self, value):
        if self.value is None:
            self.seed.append(value)
            if len(self.seed) == self.period:
                self.value = mean(self.seed)
        else:
            self.value += self.alpha * (value - self.value)
        return self.value


def features(sessions, opening_bars):
    """Generate features as each candle closes, in chronological order."""
    emas = {period: Average(period) for period in EMA_PERIODS}
    atr, gain, loss = (Average(14, D(1) / 14) for _ in range(3))
    macd_signal = Average(9)
    closes, highs, lows = (deque(maxlen=20) for _ in range(3))
    prior_close = None
    previous_day = None
    for day, bars in sessions:
        result = []
        range_high = range_low = None
        weighted, volume, vwap_valid = D(0), 0, True
        for i, bar in enumerate(bars):
            close = bar.close
            ema = {period: series.update(close) for period, series in emas.items()}
            tr = bar.high - bar.low
            rsi = None
            if prior_close is not None:
                tr = max(tr, abs(bar.high - prior_close), abs(bar.low - prior_close))
                gains = gain.update(max(D(0), close - prior_close))
                losses = loss.update(max(D(0), prior_close - close))
                if losses is not None:
                    rsi = (
                        D(50)
                        if not gains and not losses
                        else D(100)
                        if not losses
                        else D(100) - D(100) / (1 + gains / losses)
                    )
            atr_now = atr.update(tr)
            sma = upper = lower = None
            closes.append(close)
            if len(closes) == 20:
                sma = mean(closes)
                sd = (sum((item - sma) ** 2 for item in closes) / 20).sqrt()
                upper, lower = sma + 2 * sd, sma - 2 * sd
            macd = signal = None
            if ema[26] is not None:
                macd = ema[12] - ema[26]
                signal = macd_signal.update(macd)
            if i < opening_bars:
                range_high = bar.high if range_high is None else max(range_high, bar.high)
                range_low = bar.low if range_low is None else min(range_low, bar.low)
            if not bar.volume:
                vwap_valid = False
            else:
                volume += bar.volume
                weighted += (bar.high + bar.low + close) * bar.volume / 3
            result.append(
                {
                    "ema": ema,
                    "atr": atr_now,
                    "rsi": rsi,
                    "sma": sma,
                    "bollinger_upper": upper,
                    "bollinger_lower": lower,
                    "macd": macd,
                    "macd_signal": signal,
                    "macd_histogram": macd - signal if signal is not None else None,
                    "previous_day_high": previous_day[0] if previous_day else None,
                    "previous_day_low": previous_day[1] if previous_day else None,
                    "opening_high": range_high if i >= opening_bars - 1 else None,
                    "opening_low": range_low if i >= opening_bars - 1 else None,
                    "support": min(lows) if len(lows) == 20 else None,
                    "resistance": max(highs) if len(highs) == 20 else None,
                    "vwap": weighted / volume if vwap_valid and volume else None,
                }
            )
            highs.append(bar.high)
            lows.append(bar.low)
            prior_close = close
        previous_day = (max(bar.high for bar in bars), min(bar.low for bar in bars))
        yield day, bars, result
