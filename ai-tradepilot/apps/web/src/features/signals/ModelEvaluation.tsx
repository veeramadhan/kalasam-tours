"use client";

import { useCallback } from "react";
import { TableScroll } from "@/components/ui/TableScroll";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import type { MLModel } from "@/lib/ml-contracts";
import { probability } from "./ResearchSignal";

const classNames = ["Bearish", "Neutral", "Bullish"];
const net = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

export function ModelEvaluation({ model }: { model: MLModel }) {
  const evaluate = useCallback((signal: AbortSignal) => browserApi.mlEvaluation(model.id, signal), [model.id]);
  const compare = useCallback((signal: AbortSignal) => browserApi.mlComparison(model.dataset_id, signal), [model.dataset_id]);
  const result = usePaperQuery(evaluate);
  const comparison = usePaperQuery(compare);
  const data = result.data;
  if (!data) return <p role="status">{result.error ?? "Loading held-out evaluation…"}</p>;
  const m = data.metrics;
  const range = data.uncertainty?.accuracy_95;
  const ranked = [...data.feature_importance].sort((a, b) => b.importance - a.importance).slice(0, 12);

  return <div className="stack">
    <section className="card feature-card">
      <h2>Held-out Model Comparison</h2>
      <p className="muted-note">Same dataset · {model.index} · {model.interval} · {model.horizon} candle horizon</p>
      {comparison.data?.length ? <TableScroll label="Held-out model comparison"><table>
        <thead><tr><th>Algorithm</th><th>Samples</th><th>Accuracy</th><th>Balanced accuracy</th><th>Macro F1</th><th>Log loss</th><th>Brier</th><th>Coverage ≥ 50%</th></tr></thead>
        <tbody>{comparison.data.map(({ model: other, metrics }) => <tr key={other.id}>
          <td>{other.algorithm} · {other.id.slice(0, 8)}</td><td>{metrics.samples}</td><td>{probability(metrics.accuracy)}</td>
          <td>{probability(metrics.balanced_accuracy)}</td><td>{metrics.macro_f1.toFixed(3)}</td>
          <td>{metrics.log_loss.toFixed(3)}</td><td>{metrics.brier.toFixed(3)}</td><td>{probability(metrics.coverage_at_50)}</td>
        </tr>)}</tbody>
      </table></TableScroll> : <p role="status">{comparison.error ?? "Loading model comparison…"}</p>}
      {range?.length === 2 && <p>Selected model accuracy 95% session-block interval {probability(range[0])}–{probability(range[1])} across {data.uncertainty?.session_count} sessions.</p>}
      <p className="muted-note">Holdout results measure classification. Repeated tuning against these results can overfit.</p>
    </section>
    <div className="feature-grid">
      <section className="card feature-card">
        <h2>Confusion Matrix</h2>
        <TableScroll label="Confusion matrix"><table>
          <thead><tr><th>Actual / predicted</th>{classNames.map((name) => <th key={name}>{name}</th>)}</tr></thead>
          <tbody>{m.confusion.map((row, i) => <tr key={classNames[i]}><th scope="row">{classNames[i]}</th>
            {row.map((count, j) => <td key={classNames[j]}>{count}</td>)}</tr>)}</tbody>
        </table></TableScroll>
        <div className="list-lines">{Object.entries(m.classes).map(([label, row]) => <div key={label}>{label}<span>
          n={row.support} · Precision {row.precision === null ? "—" : probability(row.precision)} · Recall {row.recall === null ? "—" : probability(row.recall)}
        </span></div>)}</div>
      </section>
      <section className="card feature-card">
        <h2>Probability Calibration</h2>
        <p className="muted-note">Estimated probability in cyan · Observed accuracy in green</p>
        <div className="ml-calibration" aria-label="Calibration by probability bin">
          {m.calibration.map((bin) => <div key={bin.confidence}>
            <div className="ml-cal-bars"><span style={{ width: probability(bin.confidence) }} />
              <span style={{ width: probability(bin.accuracy) }} /></div>
            <span>{probability(bin.confidence)} / {probability(bin.accuracy)} · n={bin.count}</span>
          </div>)}
        </div>
      </section>
      <section className="card feature-card">
        <h2>Feature Importance</h2>
        {ranked.length ? <div className="list-lines">{ranked.map((row) =>
          <div key={row.feature}>{row.feature.replaceAll("_", " ")}<span>{probability(row.importance)}</span></div>)}
          </div> : <p>The majority baseline has no feature importance.</p>}
      </section>
      <section className="card feature-card">
        <h2>Evaluation Windows and Regimes</h2>
        <div className="list-lines">
          {Object.entries(data.periods).map(([label, span]) => <div key={label}>{label.replaceAll("_", " ")}<span>{span.start} to {span.end} · n={span.samples}</span></div>)}
          {Object.entries(data.regimes).map(([label, row]) => <div key={label}>{label.replaceAll("_", " ")}<span>
            {probability(row.accuracy)} accuracy · n={row.samples}</span></div>)}
          {data.walk_forward.map((row) => <div key={row.validation.start}>Walk-forward · {row.validation.start}<span>
            {probability(row.uncalibrated.accuracy)} uncalibrated accuracy · n={row.validation.samples}</span></div>)}
        </div>
        {data.modeled_research && <p>{data.modeled_research.label}. Opening range without filter {net.format(Number(data.modeled_research.unfiltered.net_pnl))}
          {" "}({data.modeled_research.unfiltered.total_trades} trades). With the model filter {net.format(Number(data.modeled_research.filtered.net_pnl))}
          {" "}({data.modeled_research.filtered.total_trades} trades).</p>}
      </section>
    </div>
    <section className="card feature-card">
      <h2>Historical Prediction Evaluation</h2>
      <p className="muted-note">Most recent held-out rows · No orders generated</p>
      <TableScroll label="Held-out predictions"><table><thead><tr>
        <th>Input candle (IST)</th><th>Target closes (IST)</th><th>Actual</th><th>Predicted</th><th>Bearish</th><th>Neutral</th><th>Bullish</th>
      </tr></thead><tbody>{data.held_out_predictions.slice(-40).reverse().map((row) => <tr key={row.candle_at}>
        <td>{marketTimestamp(row.candle_at)}</td><td>{marketTimestamp(row.target_at)}</td><td>{row.actual}</td><td>{row.predicted}</td>
        <td>{probability(row.probabilities.bearish)}</td><td>{probability(row.probabilities.neutral)}</td><td>{probability(row.probabilities.bullish)}</td>
      </tr>)}</tbody></table></TableScroll>
    </section>
  </div>;
}
