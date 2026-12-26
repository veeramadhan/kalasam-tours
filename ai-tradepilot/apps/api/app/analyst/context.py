from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import select

from app.agent.service import records
from app.analyst.contracts import Fact
from app.brokers.base import IST, ProviderError
from app.market_data.candles import CandleSnapshot
from app.ml.contracts import InferenceRequest
from app.ml.inference import current_model, inference
from app.models import (
    AgentRecord,
    MLEvaluation,
    MLModel,
    PaperOrder,
    PaperRisk,
    ResearchJob,
    ResearchResult,
)
from app.paper.engine import DAILY_LOSS, MAX_ENTRIES, MAX_RISK
from app.research.history import grid
from app.research.indicators import features

LABELS = {"nifty": "NIFTY 50", "bank-nifty": "BANK NIFTY"}
REJECTIONS = {
    "unverified_depth": "Upstox executable bid and ask lack a verified exchange timestamp.",
    "market_closed": "The NSE derivatives session was closed.",
    "offline_source": "Offline pricing is ineligible for execution.",
    "stale_quote": "Executable depth was stale.",
    "position_limit": "An open paper position already exists.",
    "trade_risk": "Planned loss exceeded the per-trade risk budget.",
    "daily_loss": "The daily loss threshold had been reached.",
    "buying_power": "Available cash did not cover the proposed cost and charges.",
    "invalid_lot": "Quantity did not match the exchange lot size.",
    "kill_switch": "The persistent kill switch blocked entries.",
    "invalid_contract": "The contract was unavailable or expired.",
    "insufficient_liquidity": "Displayed depth could not cover the requested quantity.",
}


def value(number, digits=2):
    if number is None:
        return "unavailable"
    try:
        number = Decimal(str(number))
        return f"{number:.{digits}f}" if number.is_finite() else "unavailable"
    except (TypeError, ValueError, ArithmeticError):
        return "unavailable"


def timestamp(item):
    return item.astimezone(IST).isoformat() if item is not None else None


def technical(market, candles, interval, now):
    grouped = defaultdict(list)
    for bar in sorted(candles, key=lambda item: item.observed_at):
        grouped[bar.observed_at.astimezone(IST).date()].append(bar)
    days = sorted(grouped)
    contiguous = []
    detail = None
    previous_day = None
    for day in days:
        try:
            if previous_day is not None:
                missing = previous_day + timedelta(days=1)
                while missing < day:
                    if market.provider.session_windows(
                        datetime.combine(missing, time.min, IST), "NSE"
                    ):
                        contiguous = []
                        break
                    missing += timedelta(days=1)
            previous_day = day
            first = grouped[day][0].observed_at
            windows = market.provider.session_windows(first, "NSE")
        except ProviderError:
            contiguous = []
            continue
        times = grid([[start.isoformat(), end.isoformat()] for start, end in windows], interval)
        expected = [stamp for stamp, end in times.items() if end <= now]
        observed = [bar.observed_at for bar in grouped[day]]
        if observed != expected or not observed:
            contiguous = []
            continue
        contiguous.append((day, grouped[day]))
        if day == days[-1]:
            detail = times[observed[-1]]
    if not detail or not contiguous:
        return None
    computed = list(features(contiguous, 2))
    day, last, indicators = computed[-1]
    prior_atr = [point["atr"] for _, _, values in computed for point in values][:-1]
    prior_atr = [value for value in prior_atr if value is not None][-20:]
    data = indicators[-1]
    current_atr = data["atr"]
    if current_atr is not None and len(prior_atr) == 20:
        baseline = median(prior_atr)
        volatility = (
            "above" if current_atr > baseline else "below" if current_atr < baseline else "at"
        )
        data["atr_comparison"] = f"ATR is {volatility} its previous 20-bar median."
    else:
        data["atr_comparison"] = "ATR regime comparison needs more completed candles."
    return day, last[-1], data, detail


def build_context(state, db, owner, scope, now=None):
    now = now or datetime.now(UTC)
    market = state.market
    facts = []

    def add(id_, topic, summary, source, at=None):
        facts.append(
            Fact(
                id=id_,
                topic=topic,
                text=summary,
                source=source,
                as_of=timestamp(at) if isinstance(at, datetime) else at,
            )
        )

    label = LABELS[scope.index]
    provider = market.provider.source
    session = "unknown"
    observed = None
    latest = None
    freshness = "unavailable"
    candle_freshness = "unavailable"
    candle_completed = candle_expected = None
    add(
        "index_scope", "market",
        f"Grounding covers {label} only. Select the other index for a separate analysis. "
        "Cross-index comparisons are unavailable.",
        "TradePilot grounding scope",
    )
    if provider == "upstox":
        report = market.overview(scope.index, scope.interval, now)
        session = report.session
        add("session", "market", f"{label} NSE session is {session}.", "Upstox market timings", now)
        if report.quote is not None and report.quote_quality not in (
            "future_timestamp",
            "missing_timestamp",
        ):
            quote = report.quote
            observed = quote.observed_at
            fresh_open = session == "open" and report.quote_quality == "fresh"
            freshness = (
                "fresh_open_session" if fresh_open else f"last_observation_{report.quote_quality}"
            )
            add(
                "quote",
                "market",
                f"{'Fresh open-session' if fresh_open else 'Last observed, not live'} "
                f"index level {value(quote.price)} points. Quote quality {report.quote_quality}.",
                "Upstox index quote",
                observed,
            )
        else:
            add(
                "quote",
                "market",
                "No index price with a usable exchange observation timestamp.",
                "Upstox index quote",
                now,
            )
        candle_freshness = report.candle_freshness
        candle_completed = report.candle_completed_at
        candle_expected = report.candle_expected_at
        if report.candles:
            latest = report.candles[-1].observed_at
            add(
                "candle",
                "market",
                f"Last available {scope.interval} candle close "
                f"{value(report.candles[-1].close)} points. "
                f"Completed candle status: {candle_freshness.replace('_', ' ')}.",
                "Upstox completed candles",
                candle_completed,
            )
        result = (
            technical(market, report.candles, scope.interval, now)
            if candle_freshness == "latest_completed" else None
        )
        if result:
            day, bar, data, completed = result
            ema = data["ema"]
            regime = "insufficient warm-up"
            if ema[50] is not None:
                regime = (
                    "uptrend by EMA20 above EMA50"
                    if ema[20] > ema[50]
                    else (
                        "downtrend by EMA20 below EMA50"
                        if ema[20] < ema[50]
                        else "flat EMA20/EMA50 regime"
                    )
                )
            src = "TradePilot indicators on completed Upstox candles"
            historical = completed.astimezone(IST).date() != now.astimezone(IST).date() or (
                session != "open"
            )
            prefix = f"Historical, as of {timestamp(completed)}. " if historical else ""
            add(
                "trend",
                "technical",
                f"{prefix}{regime}. EMA9 {value(ema[9])}; EMA20 {value(ema[20])}; "
                f"EMA50 {value(ema[50])}; EMA200 {value(ema[200])}; SMA20 {value(data['sma'])}.",
                src,
                completed,
            )
            add(
                "levels",
                "technical",
                f"{prefix}Prior 20-bar support {value(data['support'])}, "
                f"resistance {value(data['resistance'])}. "
                f"Previous verified session high/low {value(data['previous_day_high'])} / "
                f"{value(data['previous_day_low'])}. Opening range for {day} "
                f"{value(data['opening_low'])} to {value(data['opening_high'])}.",
                src,
                completed,
            )
            add(
                "volatility",
                "volatility",
                f"{prefix}ATR14 {value(data['atr'])} points; RSI14 {value(data['rsi'])}; "
                f"MACD {value(data['macd'])}, signal {value(data['macd_signal'])}. "
                f"Bollinger bands {value(data['bollinger_lower'])} "
                f"to {value(data['bollinger_upper'])}. {data['atr_comparison']}",
                src,
                completed,
            )
        else:
            reason = (
                "Indicators withheld because the latest expected candle is unavailable."
                if candle_freshness != "latest_completed"
                else "Session alignment or candle warm-up is unavailable."
            )
            for topic in ("technical", "volatility"):
                add(f"{topic}_gap", topic, reason, "TradePilot coverage checks", now)

        catalog = market.instruments(scope.index, now)
        expiry = scope.expiry or next(iter(catalog.expiries), None)
        data = market.options(scope.index, expiry, now) if expiry in catalog.expiries else None
        if data and data.rows and not data.error:
            add(
                "chain",
                "options",
                f"Expiry {expiry}; derivatives session {data.session}. "
                f"{len(data.rows)} strikes returned. Timestamp is backend receipt only; "
                "per-contract exchange freshness is unavailable.",
                "Upstox option chain",
                data.received_at,
            )
            reference = report.quote.price if observed else None
            rows = (
                sorted(data.rows, key=lambda row: abs(row.strike - reference))[:2]
                if reference is not None
                else data.rows[len(data.rows) // 2 : len(data.rows) // 2 + 2]
            )
            for i, row in enumerate(rows):
                legs = []
                for side, leg in (("CE", row.call), ("PE", row.put)):
                    if leg:
                        legs.append(
                            f"{side} last premium ₹{value(leg.last_price)}, "
                            f"OI {value(leg.open_interest, 0)}, "
                            f"IV {value(leg.iv)}, "
                            f"Δ {value(leg.delta, 3)}, Γ {value(leg.gamma, 4)}, "
                            f"Θ {value(leg.theta, 3)}, vega {value(leg.vega, 3)}"
                        )
                add(
                    f"strike_{i}",
                    "options",
                    f"Strike {value(row.strike)}. " + " · ".join(legs),
                    "Upstox option chain snapshot",
                    data.received_at,
                )
        else:
            add(
                "chain",
                "options",
                "No verified option-chain observations for the requested expiry.",
                "Upstox option chain",
                now,
            )
    else:
        add(
            "session",
            "market",
            f"{label} market observations unavailable while Upstox is disabled.",
            "TradePilot provider state",
            now,
        )
        add(
            "technical_gap",
            "technical",
            "Technical levels require real completed candles.",
            "TradePilot coverage checks",
            now,
        )
        add(
            "chain",
            "options",
            "A verified option chain is unavailable.",
            "TradePilot provider state",
            now,
        )

    add(
        "expiry_limit",
        "options",
        "Expired option premiums are unavailable for options P&L research.",
        "TradePilot data coverage",
        now,
    )
    add(
        "vwap_limit",
        "volatility",
        "Genuine traded index volume is unavailable for VWAP.",
        "TradePilot index data coverage",
        now,
    )
    add(
        "opening_rule",
        "research",
        "Opening-range research waits for a completed range, then "
        "tests a price breakout, with next-eligible-candle entry, ATR stop and session exit.",
        "TradePilot Strategy Lab rules",
        now,
    )

    rows = db.execute(
        select(ResearchJob, ResearchResult)
        .join(ResearchResult)
        .where(
            ResearchJob.user_id == owner,
            ResearchJob.config["index"].astext == scope.index,
            ResearchJob.config["interval"].astext == scope.interval,
        )
        .order_by(ResearchJob.created_at.desc())
        .limit(2)
    )
    for i, (job, result) in enumerate(rows):
        metrics = result.payload["metrics"]
        segments = result.payload.get("segments", [])
        if not segments:
            continue
        segment = segments[-1]
        name = job.config["strategy"]
        if name not in {"ema", "opening-range", "mean-reversion", "previous-day", "vwap"}:
            continue
        gross = metrics.get("gross_pnl")
        explanation = ""
        if gross is not None and Decimal(metrics["net_pnl"]) < 0:
            explanation = (
                " The modeled result was already negative before charges."
                if Decimal(gross) < 0
                else " Estimated charges exceeded the gross result."
            )
        add(
            f"backtest_{i}",
            "research",
            f"{name} modeled underlying-index holdout "
            f"{segment['start']} to {segment['end']}: {int(metrics['total_trades'])} trades, "
            f"gross ₹{value(metrics.get('gross_pnl'))}, net ₹{value(metrics['net_pnl'])}, "
            f"estimated charges ₹{value(metrics['charges'])}, "
            f"drawdown ₹{value(metrics['max_drawdown'])}." + explanation,
            f"Strategy Lab run {job.id}",
            segment["end"],
        )
    if not any(fact.id.startswith("backtest") for fact in facts):
        add(
            "backtest_missing",
            "research",
            "No completed Strategy Lab result for this scope.",
            "TradePilot Strategy Lab",
            now,
        )

    candidate = db.scalar(
        records(owner, "signal")
        .where(
            AgentRecord.payload["index"].astext == scope.index,
            AgentRecord.payload["interval"].astext == scope.interval,
        )
        .order_by(AgentRecord.created_at.desc())
        .limit(1)
    )
    if candidate:
        item = candidate.payload
        add(
            "agent_candidate",
            "research",
            f"Historical {item['strategy']} research candidate on the {item['candle']} candle. "
            f"Direction {item['direction']}, regime {item['regime']}; "
            f"execution blocked by {item['rejection']}.",
            "Research agent journal",
            candidate.created_at,
        )
    daily = db.scalar(records(owner, "report").order_by(AgentRecord.created_at.desc()).limit(1))
    if daily:
        item = daily.payload
        add(
            "agent_daily",
            "research",
            f"Agent report for {daily.key}, across configured indexes: "
            f"{item['available']} available cycles, {item['candidates']} candidates, "
            f"{item['abstentions']} abstentions.",
            "Research agent daily report",
            daily.created_at,
        )

    approved = current_model(
        db, owner, InferenceRequest(index=scope.index, interval=scope.interval)
    )
    if (
        state.enable_ml_inference
        and approved is not None
        and candle_freshness == "latest_completed"
    ):
        prediction = inference(
            state.engine,
            market.candle_data,
            InferenceRequest(index=scope.index, interval=scope.interval),
            approved,
            now,
            snapshot=CandleSnapshot(candles=report.candles, freshness=candle_freshness),
        )
        if prediction["status"] == "available":
            readings = ", ".join(
                f"{side} {value(probability * 100)}%"
                for side, probability in prediction["probabilities"].items()
            )
            add(
                "prediction",
                "models",
                f"Approved {approved.algorithm} research model; "
                f"{prediction['horizon']}-candle horizon; calibrated probabilities {readings}.",
                f"ML research model {approved.id}",
                prediction["completed_at"],
            )
    if not any(fact.id == "prediction" for fact in facts):
        add(
            "prediction",
            "models",
            "No approved, available research prediction for this scope.",
            "TradePilot ML registry",
            now,
        )
    add(
        "model_limit",
        "models",
        "Index-direction classification is research only. Option profitability is unknown.",
        "TradePilot ML evaluation policy",
        now,
    )
    if scope.include_drafts:
        draft_scope = (
            MLModel.user_id == owner,
            MLModel.status == "draft",
            MLModel.symbol == scope.index,
            MLModel.interval == scope.interval,
        )
        latest_run = (
            select(MLModel.job_id)
            .where(*draft_scope)
            .order_by(MLModel.created_at.desc())
            .limit(1)
            .correlate(None)
            .scalar_subquery()
        )
        models = db.execute(
            select(MLModel, MLEvaluation)
            .join(MLEvaluation)
            .where(*draft_scope, MLModel.job_id == latest_run)
            .order_by(MLModel.algorithm)
            .limit(4)
        ).all()
        for i, (model, evaluation) in enumerate(models):
            metrics = evaluation.payload["metrics"]
            end = evaluation.payload["periods"]["held_out"]["end"]
            add(
                f"draft_{i}",
                "models",
                f"Draft {model.algorithm} evaluation only, {metrics['samples']} held-out labels: "
                f"accuracy {value(metrics['accuracy'] * 100)}%, macro F1 "
                f"{value(metrics['macro_f1'], 3)}, log loss {value(metrics['log_loss'], 3)}.",
                f"ML evaluation {model.id}",
                end,
            )

        if len(models) > 1:
            highest_accuracy = max(models, key=lambda item: item[1].payload["metrics"]["accuracy"])
            highest_f1 = max(models, key=lambda item: item[1].payload["metrics"]["macro_f1"])
            add(
                "comparison",
                "models",
                f"On this shared holdout, {highest_accuracy[0].algorithm} led raw accuracy and "
                f"{highest_f1[0].algorithm} led macro F1. These are classification metrics.",
                "TradePilot shared-holdout comparison",
                end,
            )

    account = state.paper.account(db, owner)
    summary = state.paper.summary(db, account)
    risk = db.get(PaperRisk, account.id)
    add(
        "account",
        "risk",
        f"Paper cash ₹{value(summary.cash_balance)}, "
        f"equity ₹{value(summary.equity)}, day P&L ₹{value(summary.daily_pnl)}, "
        f"remaining daily risk ₹{value(summary.remaining_daily_risk)}.",
        "Paper account",
        now,
    )
    add(
        "limits",
        "risk",
        f"Max per-trade planned risk ₹{MAX_RISK}; daily loss threshold ₹{DAILY_LOSS}; "
        f"{MAX_ENTRIES} entries per session; one open position; "
        f"maximum spread {risk.spread_bps} bps; "
        f"quote age limit {risk.freshness_seconds}s. "
        f"Kill switch {'active' if risk.killed else 'inactive'}.",
        "Deterministic paper risk settings",
        now,
    )
    if not summary.execution_depth_supported:
        add(
            "execution",
            "risk",
            "Paper execution is ineligible: unverified_depth. "
            + REJECTIONS["unverified_depth"]
            + " Automatic entries are disabled.",
            "Paper execution gate",
            now,
        )
    else:
        add(
            "execution",
            "risk",
            "Manual execution still requires the deterministic risk engine.",
            "Paper execution gate",
            now,
        )
    order = db.scalar(
        select(PaperOrder)
        .where(
            PaperOrder.account_id == account.id,
            PaperOrder.status == "rejected",
        )
        .order_by(PaperOrder.created_at.desc())
        .limit(1)
    )
    if order:
        add(
            "rejection",
            "risk",
            REJECTIONS.get(order.rejection, "The paper risk engine rejected the order."),
            f"Paper order {order.id}",
            order.created_at,
        )
    return {
        "index": scope.index,
        "interval": scope.interval,
        "instrument": label,
        "session": session,
        "source": provider,
        "checked_at": timestamp(now),
        "quote_at": timestamp(observed),
        "candle_at": timestamp(latest),
        "candle_completed_at": timestamp(candle_completed),
        "candle_expected_at": timestamp(candle_expected),
        "candle_freshness": candle_freshness,
        "freshness": freshness,
        "facts": [fact.model_dump() for fact in facts],
    }
