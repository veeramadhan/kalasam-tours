STRATEGIES = {
    "ema": (
        "EMA trend continuation",
        "EMA9 recross above EMA20 with EMA20 above EMA50",
        "Close below EMA20",
        "50-bar EMA warm-up",
    ),
    "opening-range": (
        "Opening range breakout",
        "Close crosses above the completed opening range",
        "Close below opening-range high",
        "Completed opening range",
    ),
    "mean-reversion": (
        "RSI and Bollinger mean reversion",
        "Close below lower band with low RSI",
        "Close reaches the middle band",
        "20 bars and warmed RSI",
    ),
    "previous-day": (
        "Previous-day breakout",
        "Close crosses above the preceding session high",
        "Close below preceding session low",
        "A preceding complete session",
    ),
    "vwap": (
        "VWAP pullback",
        "Close recrosses VWAP from below",
        "Close falls below VWAP",
        "Valid traded volume throughout the session",
    ),
}


def signal(name, bar, previous, now, prior, rsi_threshold):
    ema = now["ema"]
    before = prior["ema"]
    close = bar.close
    if name == "ema":
        ready = ema[50] is not None and before[20] is not None
        return (
            ready and ema[20] > ema[50] and before[9] <= before[20] and ema[9] > ema[20],
            ema[20] is not None and close < ema[20],
        )
    if name == "opening-range":
        line = now["opening_high"]
        return (
            line is not None
            and prior["opening_high"] is not None
            and previous.close <= line < close,
            line is not None and close < line,
        )
    if name == "mean-reversion":
        return (
            now["rsi"] is not None
            and now["bollinger_lower"] is not None
            and now["rsi"] < rsi_threshold
            and close < now["bollinger_lower"],
            now["sma"] is not None and close >= now["sma"],
        )
    if name == "previous-day":
        high, low = now["previous_day_high"], now["previous_day_low"]
        return high is not None and previous.close <= high < close, low is not None and close < low
    line = now["vwap"]
    return (
        line is not None
        and prior["vwap"] is not None
        and previous.close <= prior["vwap"]
        and close > line,
        line is not None and close < line,
    )
