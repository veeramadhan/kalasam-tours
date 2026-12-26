from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from statistics import mean

from app.intelligence.evidence import BAR5, DECISION, QUOTE, SIGNAL, STEP, daily, key_for

HORIZONS = (5, 15, 30, 60)
SLIP = Decimal("0.0005")
FEES = Decimal("0.001")
PAISE = Decimal("0.01")


def metric(values):
    return {"scored": len(values), "correct": sum(values),
            "accuracy": sum(values) / len(values) if values else None}


def moves(bars, expected, reference, direction, stop, target):
    path = []
    for stamp in expected:
        candle = bars.get(stamp)
        if candle is None:
            break
        path.append(candle)
    if not path:
        return {"mfe_pct": None, "mae_pct": None, "level_outcome": "unavailable"}
    high = max(Decimal(bar["high"]) for bar in path)
    low = min(Decimal(bar["low"]) for bar in path)
    favorable, adverse = ((high-reference, low-reference) if direction == 1 else
                          (reference-low, reference-high))
    outcome = "neither" if len(path) == len(expected) else "incomplete_path"
    for bar in path:
        high_hit = Decimal(bar["high"]) >= (target if direction == 1 else stop)
        low_hit = Decimal(bar["low"]) <= (stop if direction == 1 else target)
        if high_hit and low_hit:
            outcome = "ambiguous_same_bar"
            break
        if high_hit or low_hit:
            outcome = "target" if high_hit == (direction == 1) else "stop"
            break
    return {"mfe_pct": float(max(0, favorable)/reference*100),
            "mae_pct": float(min(0, adverse)/reference*100),
            "level_outcome": outcome, "complete_path": len(path) == len(expected)}


def modeled_return(entry, endpoint):
    buy = (entry * (1 + SLIP)).quantize(PAISE, rounding=ROUND_CEILING)
    sell = (endpoint * (1 - SLIP)).quantize(PAISE, rounding=ROUND_FLOOR)
    cost = buy + (buy * FEES).quantize(PAISE, rounding=ROUND_CEILING)
    proceeds = sell - (sell * FEES).quantize(PAISE, rounding=ROUND_CEILING)
    return float((proceeds - cost) / cost * 100)


def verified_depth(quote, cutoff):
    book = quote.get("depth")
    stamp = quote.get("depth_observed_at")
    if not book or not stamp or not book["buy"] or not book["sell"]:
        return False
    stamped = datetime.fromisoformat(stamp)
    received = datetime.fromisoformat(quote["received_at"])
    best_bid = max(Decimal(level["price"]) for level in book["buy"])
    best_ask = min(Decimal(level["price"]) for level in book["sell"])
    return cutoff <= stamped <= received <= stamped + timedelta(seconds=30) and best_bid <= best_ask


def build_report(db, owner, day, paper):
    signals = list(daily(db, owner, SIGNAL, day))
    quotes = {r.key: r.payload for r in daily(db, owner, QUOTE, day)}
    candles = {r.key: r.payload for r in daily(db, owner, BAR5, day)}
    events = defaultdict(list)
    for row in daily(db, owner, DECISION, day):
        events[row.payload["signal_key"]].append(row.payload)
    decisions = Counter()
    reasons = Counter()
    scores = defaultdict(list)
    modeled = defaultdict(list)
    comparisons = defaultdict(list)
    outcomes = Counter()
    versions = Counter()
    through = {}
    with_quote = with_depth = verified_books = emitted = 0
    for row in signals:
        s = row.payload
        cutoff = datetime.fromisoformat(s["cutoff"])
        end = datetime.fromisoformat(s["continuous_end"])
        options = [quotes[f"{row.key}:{source}"] for source in ("scan", "candidate", "execution")
                   if f"{row.key}:{source}" in quotes]
        published = datetime.fromisoformat(s["published_at"])
        qualified = [quote for quote in options
                     if datetime.fromisoformat(quote["received_at"]) >= published]
        observation = min(
            qualified, key=lambda item: datetime.fromisoformat(item["received_at"]), default=None,
        )
        with_quote += bool(observation)
        with_depth += any(quote.get("depth") for quote in options)
        verified_books += any(verified_depth(quote, cutoff) for quote in options)
        emitted += s["emitted"]
        if s["emitted"]:
            versions[s["strategy_version"]] += 1
        history = sorted(events[row.key], key=lambda item: item["observed_at"])
        accepted = next((item for item in history if item["status"] == "accepted"), None)
        decision = accepted or next(
            (event for event in reversed(history) if event["status"] == "rejected"),
            history[-1] if history else None,
        )
        decisions[decision["status"] if decision else "unobserved"] += 1
        if decision:
            reasons[decision["reason"]] += 1
        direction = 1 if s["direction"] == "bullish" else -1
        reference = Decimal(s["reference_price"])
        score = s["score"]
        band = ("50–64" if score < 65 else "65–79" if score < 80 else "80–89" if score < 90
                else "90–94" if score < 95 else "95–100")
        for h in HORIZONS:
            target_time = cutoff + timedelta(minutes=h)
            if target_time <= published:
                outcomes[f"{h}:before_publication"] += 1
                through[row.key, h] = {"status": "before_publication"}
                continue
            if target_time > end:
                outcomes[f"{h}:outside_session"] += 1
                through[row.key, h] = {"status": "outside_session"}
                continue
            expected = [cutoff + i * STEP for i in range(h // 5)]
            bars = {stamp: candles.get(key_for(s["instrument"], stamp)) for stamp in expected}
            endpoint = bars[expected[-1]]
            if not endpoint:
                outcomes[f"{h}:missing_observation"] += 1
                through[row.key, h] = {"status": "missing_observation"}
                continue
            price = Decimal(endpoint["close"])
            correct = int(direction * (price-reference) > 0)
            for dim, bucket in (("all", "all"), ("score_band", band),
                                ("stock", s["symbol"]), ("sector", s["sector"] or "unclassified"),
                                ("market_regime", s["regime"]), ("direction", s["direction"])):
                if s["emitted"]:
                    scores[dim, bucket, h].append(correct)
            for rule, prediction in s["shadow"].items():
                if prediction and s["emitted"]:
                    shadow_sign = 1 if prediction == "bullish" else -1
                    comparisons[s["strategy_version"], rule, h].append(
                        (correct, int(shadow_sign*(price-reference) > 0))
                    )
            path = moves(bars, expected, reference, direction, Decimal(str(s["stop_loss"])),
                         Decimal(str(s["target"])))
            outcomes[f"{h}:{path['level_outcome']}"] += 1
            if (s["emitted"] and direction == 1 and observation
                    and datetime.fromisoformat(observation["received_at"]) < target_time):
                quote_price = Decimal(observation["price"])
                low, high = map(lambda value: Decimal(str(value)), s["entry_zone"])
                modeled_entry = (quote_price * (1 + SLIP)).quantize(PAISE, rounding=ROUND_CEILING)
                if (low <= quote_price <= modeled_entry <= high
                        and Decimal(str(s["stop_loss"])) < quote_price
                        and modeled_entry < Decimal(str(s["target"]))):
                    modeled[h].append(modeled_return(quote_price, price))
            through[row.key, h] = {
                "status": "observed", "close": str(price), "observed_at": endpoint["observed_at"],
                "received_at": endpoint["received_at"],
                "move_pct": float((price/reference-1)*100), "correct": bool(correct), **path,
            }
    realized = [Decimal(row.payload["pnl"])
                for row in daily(db, owner, "eq-paper-trade", day)]
    paper = dict(paper, closed_trades=len(realized),
                 expectancy_pnl=str(mean(realized).quantize(PAISE)) if realized else None)
    return {
        "day": day.isoformat(), "signals": emitted, "candidates": len(signals),
        "first_quotes": with_quote, "strategy_versions": dict(versions),
        "quotes_with_depth": with_depth, "quotes_with_verified_depth": verified_books,
        "bars_5m": len(candles), "decisions": dict(decisions),
        "reasons": dict(reasons), "outcomes": dict(outcomes), "paper": paper,
        "accuracy": [dict(dimension=d, group=g, horizon=h, **metric(v))
                     for (d, g, h), v in sorted(scores.items())],
        "expectancy": [dict(horizon=h, observations=len(v), net_pct=mean(v))
                       for h, v in sorted(modeled.items())],
        "shadow": [
            dict(strategy=rule, scanner_version=version, horizon=h,
                 active=metric([a for a, _ in v]), shadow=metric([b for _, b in v]))
            for (version, rule, h), v in sorted(comparisons.items())
        ],
        "signal_outcomes": {f"{key}:{h}": data for (key, h), data in through.items()},
    }
