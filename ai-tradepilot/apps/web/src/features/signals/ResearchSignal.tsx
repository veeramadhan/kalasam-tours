"use client";

import { useEffect, useState } from "react";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import type { MLScope, MLSignal } from "@/lib/ml-contracts";
import { paperError, usePaper } from "@/features/paper-trading/PaperContext";

const messages: Record<string, string> = {
  no_approved_model: "No approved research model for this index, timeframe and horizon.",
  session_closed: "Research inference is unavailable outside the verified NSE session.",
  stale_candle: "The expected completed candle is stale or missing.",
  no_completed_candle: "Waiting for the first completed candle.",
  features_missing_or_warmup: "Feature warm-up is incomplete. Synchronize recent historical sessions.",
  low_confidence: "The highest calibrated probability is below the required threshold.",
  distribution_drift: "Recent features differ materially from the training reference.",
  horizon_exceeds_session: "Too few candles remain in this session for the selected horizon.",
  feature_schema_mismatch: "Model feature schema is incompatible.",
};

export const probability = (value: number) => `${(value * 100).toFixed(1)}%`;

export function PredictionView({ signal }: { signal: MLSignal }) {
  return <div className="list-lines" aria-live="polite">
    {signal.status === "available" && signal.probabilities ? <>
      <div>Predicted index class <span>{signal.predicted}</span></div>
      <div>Calibrated bullish probability <span>{probability(signal.probabilities.bullish)}</span></div>
      <div>Calibrated bearish probability <span>{probability(signal.probabilities.bearish)}</span></div>
      <div>Calibrated neutral probability <span>{probability(signal.probabilities.neutral)}</span></div>
    </> : <p>{messages[signal.code ?? ""] ?? signal.code?.replaceAll("_", " ") ?? "Prediction unavailable."}</p>}
    {signal.model_id && <div>Model version <span>{signal.algorithm} · {signal.model_id.slice(0, 8)}</span></div>}
    <div>Horizon <span>{signal.horizon} × {signal.interval}</span></div>
    {signal.candle_at && <div>Input candle <span>{marketTimestamp(signal.candle_at)}</span></div>}
    {signal.age_seconds !== null && <div>Candle age after completion <span>{signal.age_seconds}s</span></div>}
    <div>Features available <span>{signal.feature_count} / {signal.required_features}</span></div>
    {signal.regime && <div>Market regime <span>{signal.regime.replaceAll("_", " ")}</span></div>}
    <div>Checked at <span>{marketTimestamp(signal.predicted_at)}</span></div>
  </div>;
}

export function ResearchSignal({ index, interval, horizon }: MLScope) {
  const { revision } = usePaper();
  const [state, setState] = useState<{ scope: string; signal?: MLSignal; error?: string }>();
  const scope = `${index}:${interval}:${horizon}`;
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const signal = await browserApi.mlSignal({ index, interval, horizon }, controller.signal);
        if (!controller.signal.aborted) setState({ scope, signal });
      } catch (error) {
        if (!controller.signal.aborted) setState({ scope, error: paperError(error) });
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(load, 30000);
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [index, interval, horizon, revision, scope]);
  const current = state?.scope === scope ? state : undefined;
  return <section className="card feature-card">
    <h2>Approved Index Research Signal</h2>
    <p className="muted-note">Research only · Independent of paper execution permission</p>
    {current?.signal ? <PredictionView signal={current.signal} /> :
      <p role="status">{current?.error ?? "Checking approved research models…"}</p>}
  </section>;
}
