"use client";

import { useCallback, useState } from "react";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";

const horizons = [5, 15, 30, 60];
const dimensions = [
  ["score_band", "Score band"], ["direction", "Direction"], ["stock", "Stock"],
  ["sector", "Sector"], ["market_regime", "Market regime"],
];
const percentage = (value: number | null) => value === null ? "—" : `${(value * 100).toFixed(1)}%`;
const friendly = (text: string) => text.replaceAll("_", " ");

export function StrategyIntelligence() {
  const [day, setDay] = useState("");
  const [dimension, setDimension] = useState("score_band");
  const [horizon, setHorizon] = useState(15);
  const read = useCallback((signal: AbortSignal) => browserApi.strategyIntelligence(signal, day), [day]);
  const query = usePaperQuery(read, 60000);
  const report = query.data?.report;
  const validation = query.data?.validation;
  const comparisons = report?.shadow.filter((row) => row.horizon === horizon) ?? [];
  const groups = report?.accuracy.filter((row) => row.dimension === dimension && row.horizon === horizon) ?? [];
  const coverage = report?.accuracy.filter((row) => row.dimension === "all") ?? [];
  const gains = report?.expectancy.find((row) => row.horizon === horizon);
  const days = Array.from(new Set([...(query.data?.available_days ?? []), ...(day ? [day] : [])]));
  return <div className="feature-stack">
    <section className="card feature-card">
      <h1>Strategy Intelligence</h1>
      <p>Directional outcomes, evidence coverage, and simulated paper performance.</p>
      <div className="scanner-form">
        <label>Session<select value={day} onChange={(event) => setDay(event.target.value)}>
          <option value="">Latest session</option>
          {days.map((value) => <option key={value} value={value}>{value}</option>)}
        </select></label>
        <label>Outcome horizon<select value={horizon} onChange={(event) => setHorizon(Number(event.target.value))}>
          {horizons.map((value) => <option key={value} value={value}>{value} minutes</option>)}
        </select></label>
      </div>
      {query.error && <p role="alert">{query.error}</p>}
      {!query.error && !report && <p role="status">{query.data ? "No strategy evidence recorded." : "Loading evidence…"}</p>}
    </section>
    {report && <>
      <section className="card feature-card">
        <h2>Evidence quality and paper P&L</h2>
        <p>{report.day} · {report.finalized ? "Finalized" : "Provisional"}</p>
        <dl className="agent-details">
          <div><dt>Signals / candidates</dt><dd>{report.signals} / {report.candidates}</dd></div>
          <div><dt>Eligible quote observations</dt><dd>{report.first_quotes}</dd></div>
          <div><dt>Candidates with depth evidence</dt><dd>{report.quotes_with_depth} available · {report.quotes_with_verified_depth} verified two-sided</dd></div>
          <div><dt>Verified five-minute candles</dt><dd>{report.bars_5m}</dd></div>
          <div><dt>Missing {horizon}-minute observations</dt><dd>{report.outcomes[`${horizon}:missing_observation`] ?? 0}</dd></div>
          <div><dt>Strategy versions</dt><dd>{Object.keys(report.strategy_versions).join(", ") || "—"}</dd></div>
          <div><dt>Paper entries</dt><dd>{report.paper.entries ?? "Unavailable"}</dd></div>
          <div><dt>Realized paper P&L</dt><dd>{report.paper.realized_pnl === null ? "Unavailable" : `₹${report.paper.realized_pnl}`}</dd></div>
          <div><dt>Paper expectancy per closed trade</dt><dd>{report.paper.expectancy_pnl === null ? "Unavailable" : `₹${report.paper.expectancy_pnl}`}</dd></div>
          <div><dt>Modeled net return per observation</dt><dd>{gains ? `${gains.net_pct.toFixed(2)}% · ${gains.observations} observations` : "Unavailable"}</dd></div>
        </dl>
        {report.paper.exit_unresolved && <p role="status">A paper exit remains unresolved.</p>}
      </section>
      <section className="card feature-card">
        <h2>Directional accuracy</h2>
        <dl className="agent-details">
          {horizons.map((value) => {
            const row = coverage.find((item) => item.horizon === value);
            return <div key={value}><dt>{value} minutes</dt><dd>{row ? `${percentage(row.accuracy)} · ${row.correct}/${row.scored}` : "—"}</dd></div>;
          })}
        </dl>
        <label>Group by <select value={dimension} onChange={(event) => setDimension(event.target.value)}>
          {dimensions.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </select></label>
        {groups.length ? <table>
          <thead><tr><th scope="col">Group</th><th scope="col">Correct / scored</th><th scope="col">Accuracy</th></tr></thead>
          <tbody>{groups.map((row) => <tr key={row.group}>
            <th scope="row">{friendly(row.group)}</th><td>{row.correct} / {row.scored}</td>
            <td>{percentage(row.accuracy)}</td>
          </tr>)}</tbody>
        </table> : <p>No scored observations at this horizon.</p>}
      </section>
      <section className="card feature-card">
        <h2>Entry decisions</h2>
        <dl className="agent-details">{Object.entries(report.decisions).map(([status, count]) =>
          <div key={status}><dt>{friendly(status)}</dt><dd>{count}</dd></div>)}</dl>
        {Object.keys(report.reasons).length ? <table>
          <thead><tr><th scope="col">Reason</th><th scope="col">Candidates</th></tr></thead>
          <tbody>{Object.entries(report.reasons).sort((a, b) => b[1] - a[1]).map(([reason, count]) =>
            <tr key={reason}><th scope="row">{friendly(reason)}</th><td>{count}</td></tr>)}</tbody>
        </table> : <p>No entry decisions recorded.</p>}
      </section>
      <section className="card feature-card">
        <h2>Research strategy comparisons</h2>
        {comparisons.length ? <table>
          <thead><tr><th scope="col">Shadow strategy</th><th scope="col">Matched samples</th>
            <th scope="col">Scanner</th><th scope="col">Shadow</th></tr></thead>
          <tbody>{comparisons.map((row) => <tr key={`${row.strategy}:${row.scanner_version}`}>
            <th scope="row">{friendly(row.strategy)}</th><td>{row.active.scored}</td>
            <td>{percentage(row.active.accuracy)}</td><td>{percentage(row.shadow.accuracy)}</td>
          </tr>)}</tbody>
        </table> : <p>No matched shadow outcomes at this horizon.</p>}
        <h3>Chronological evaluation</h3>
        {validation?.splits.length ? validation.splits.map((split) => (
          <div key={split.name}>
            <h4>{friendly(split.name)} · {split.start} to {split.end} · {split.sessions} sessions</h4>
            <ul>{split.comparisons.filter((row) => row.horizon === horizon).map((row) =>
              <li key={`${row.strategy}:${row.scanner_version}`}>{friendly(row.strategy)} · scanner {percentage(row.active.accuracy)}
                {" · shadow "}{percentage(row.shadow.accuracy)} · {row.active.scored} matched</li>)}</ul>
          </div>
        )) : <p>At least three finalized sessions are required for date splits.</p>}
      </section>
    </>}
  </div>;
}
