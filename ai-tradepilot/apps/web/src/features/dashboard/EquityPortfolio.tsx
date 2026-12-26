"use client";

import { z } from "zod";
import { browserApi } from "@/lib/api-client";
import { equityPortfolio } from "@/lib/equity-contracts";
import { formatPaperMoney } from "@/lib/paper-account";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";

const rupees = formatPaperMoney;
const ist = (value: string) => new Date(value).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });

export function EquityPortfolio() {
  const { data, error } = usePaperQuery(browserApi.equityPortfolio);
  if (error || !data) return <section className="card feature-card">
    <h2>Equity paper portfolio</h2><p role="status">{error ?? "Loading equity portfolio…"}</p>
  </section>;
  const position = data.position ?? data.unresolved;
  const metrics = [
    ["Balance", rupees(data.balance)], ["Cash", rupees(data.cash)],
    ["Invested", rupees(data.invested)], ["Realized P&L", rupees(data.realized)],
    ["Unrealized P&L", rupees(data.unrealized)], ["Remaining risk", rupees(data.remaining_risk)],
    ["Win rate", data.performance.win_rate == null ? "—" : data.performance.win_rate.toFixed(1) + "%"],
    ["Maximum realized drawdown", rupees(data.performance.max_drawdown)],
    ["Charges", rupees(data.performance.charges)],
    ["Profit factor", data.performance.profit_factor?.toFixed(2) ?? "—"],
  ];
  return <section className="card feature-card">
    <h2>Equity paper portfolio</h2>
    <p>Worker {data.worker_recent ? "reporting" : "heartbeat unavailable or stale"}
      {data.heartbeat && ` · ${ist(data.heartbeat)} IST`}
      {data.status && ` · ${data.status.replaceAll("_", " ")}`}
      {data.killed && " · kill switch active"}</p>
    <div className="grid-metrics">{metrics.map(([name, value]) => <div className="metric" key={name}>
      <div className="metric-label">{name}</div><div className="metric-val">{value}</div>
    </div>)}</div>
    <h3>Open position</h3>
    {position ? <p>{position.symbol} · {position.qty} shares · entry {rupees(position.entry)} ·
      stop {rupees(position.stop)} · target {rupees(position.target)} ·
      mark {rupees(position.mark)} ({ist(position.mark_at)} IST).
      {!data.mark_verified && " Balance and unrealized P&L use the last recorded mark."}
      {data.unresolved && " Session exit unresolved."}</p> : <p>No open equity position.</p>}
    <EquityCurve points={data.equity_curve} />
    <details open><summary>Trade history</summary><div style={{ overflowX: "auto" }}><table>
      <thead><tr>{["Stock", "Strategy", "Shares", "Entry / exit price", "Exit (IST)", "Reason", "Net P&L"].map(
        (name) => <th key={name}>{name}</th>)}</tr></thead>
      <tbody>{data.trades.map(t => <tr key={t.entry_at}><td>{t.symbol}</td><td>{t.entry_reason}</td>
        <td>{t.qty}</td><td>{rupees(t.entry)} / {rupees(t.exit)}</td><td>{ist(t.exit_at)}</td>
        <td>{t.exit_reason.replaceAll("_", " ")}</td><td>{rupees(t.pnl)}</td></tr>)}</tbody>
    </table></div></details>
    <details><summary>Realized daily returns</summary><table>
      <thead><tr><th>Date (IST)</th><th>P&L</th><th>Return</th></tr></thead>
      <tbody>{data.daily_returns.map(d => <tr key={d.date}>
        <td>{d.date}</td><td>{rupees(d.pnl)}</td><td>{d.return_pct?.toFixed(2)}%</td></tr>)}</tbody>
    </table></details>
    <details><summary>Performance breakdown</summary><div style={{ overflowX: "auto" }}><table>
      <thead><tr>{["Dimension", "Group", "Trades", "Net P&L", "Charges", "Win rate", "Profit factor", "Max drawdown"].map(
        name => <th key={name}>{name}</th>)}</tr></thead>
      <tbody>{data.breakdown.map(row => <tr key={`${row.dimension}:${row.bucket}`}>
        <td>{row.dimension.replaceAll("_", " ")}</td><td>{row.bucket}</td><td>{row.count}</td>
        <td>{rupees(row.pnl)}</td><td>{rupees(row.charges)}</td><td>{row.win_rate?.toFixed(1)}%</td>
        <td>{row.profit_factor?.toFixed(2) ?? "—"}</td><td>{rupees(row.max_drawdown)}</td></tr>)}</tbody>
    </table></div></details>
  </section>;
}

function EquityCurve({ points }: { points: z.infer<typeof equityPortfolio>["equity_curve"] }) {
  const values = [10000, ...points.map(point => Number(point.equity))];
  const low = Math.min(...values);
  const high = Math.max(...values);
  const coordinates = values.map((value, index) =>
    `${10 + 380 * index / Math.max(1, values.length - 1)},${110 - 100 * (value - low) / (high - low || 1)}`);
  return <figure>
    <figcaption>Realized equity curve by trade · {rupees(String(low))} to {rupees(String(high))}</figcaption>
    <svg role="img" aria-label="Realized equity after each completed trade" viewBox="0 0 400 120"
      style={{ width: "100%", maxWidth: 600 }}>
      <polyline points={coordinates.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  </figure>;
}
