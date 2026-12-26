"use client";

import { ColorType, LineSeries, createChart, type BusinessDay } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { TableScroll } from "@/components/ui/TableScroll";
import { marketTimestamp } from "@/lib/market-contracts";
import type { ResearchEquity, ResearchResult, ResearchTrade } from "@/lib/research-contracts";

const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const inr = (value: string | number | null) => value === null ? "—" : money.format(Number(value));
const number = (value: string | number | null) => value === null ? "—" : Number(value).toFixed(2);
const percent = (value: string | number | null) => value === null ? "—" : `${(Number(value) * 100).toFixed(2)}%`;

function Curve({ points, field, title }: {
  points: ResearchEquity[]; field: "equity" | "drawdown"; title: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || !points.length) return;
    const chart = createChart(ref.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: "#101b29" }, textColor: "#a5b6c7" },
      grid: { vertLines: { color: "#203040" }, horzLines: { color: "#203040" } },
    });
    const series = chart.addSeries(LineSeries, { color: field === "equity" ? "#56dcf2" : "#f98794" });
    series.setData(points.map((point) => {
      const [year, month, day] = point.day.split("-").map(Number);
      const time: BusinessDay = { year, month, day };
      return { time, value: Number(point[field]) };
    }));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [field, points]);
  return <section className="card feature-card">
    <h2>{title}</h2>
    {points.length ? <div ref={ref} className="chart-wrap" role="img" aria-label={title} /> : <p>No equity observations.</p>}
    {!!points.length && <p className="muted-note">Last recorded {inr(points.at(-1)![field])}</p>}
  </section>;
}

export function ResearchResults({ id, result, points, trades }: {
  id: string; result: ResearchResult; points: ResearchEquity[]; trades: ResearchTrade[];
}) {
  const m = result.metrics;
  const rows = [
    ["Starting capital", inr(m.initial_capital)], ["Final capital", inr(m.final_capital)],
    ["Gross P&L", inr(m.gross_pnl)], ["Net P&L", inr(m.net_pnl)], ["Return", percent(m.return)],
    ["Trades", m.total_trades], ["Wins / losses", `${m.wins} / ${m.losses}`], ["Win rate", percent(m.win_rate)],
    ["Average win", inr(m.average_win)], ["Average loss", inr(m.average_loss)],
    ["Profit factor", number(m.profit_factor)], ["Expectancy", inr(m.expectancy)],
    ["Maximum drawdown", inr(m.max_drawdown)], ["Sharpe", number(m.sharpe)], ["Sortino", number(m.sortino)],
    ["Estimated charges", inr(m.charges)], ["Longest loss streak", m.consecutive_losses],
  ];
  return <div className="stack">
    <section className="card feature-card">
      <div className="section-head"><h2>Held-out Performance</h2>
        <a className="chip" href={`/api/v1/research/backtests/${id}/export.csv`}>Export trades CSV</a>
      </div>
      <p className="muted-note">Underlying index model · Simulated fills · Version {result.engine_version}</p>
      <div className="research-metrics">{rows.map(([label, value]) =>
        <div className="mini-row" key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
      {!m.total_trades && <p>No trades qualified in the held-out period.</p>}
      <p>Risk rejections {Object.entries(m.risk_rejections).map(([key, value]) =>
        `${key.replaceAll("_", " ")} ${value}`).join(" · ") || "None recorded"}</p>
    </section>
    <div className="feature-grid"><Curve points={points} field="equity" title="Held-out equity (₹)" />
      <Curve points={points} field="drawdown" title="Held-out drawdown (₹)" /></div>
    <section className="card feature-card">
      <h2>Monthly Performance</h2>
      <TableScroll label="Monthly research results"><table><thead><tr><th>Month</th><th>Opening</th><th>Ending</th><th>Return</th></tr></thead>
        <tbody>{result.monthly.map((row) => <tr key={row.month}><td>{row.month}</td><td>{inr(row.opening)}</td><td>{inr(row.ending)}</td><td>{percent(row.return)}</td></tr>)}</tbody>
      </table></TableScroll>
    </section>
    <section className="card feature-card">
      <h2>Evaluation Windows</h2>
      <TableScroll label="Chronological evaluation windows"><table><thead><tr><th>Period</th><th>Training through</th><th>Start</th><th>End</th><th>Trades</th><th>Net P&L</th></tr></thead>
        <tbody>{[...result.segments, ...result.walk_forward].map((row) => <tr key={`${row.label}:${row.start}`}>
          <td>{row.label}</td><td>{"train_end" in row ? String(row.train_end) : "—"}</td><td>{row.start}</td><td>{row.end}</td><td>{row.metrics.total_trades}</td><td>{inr(row.metrics.net_pnl)}</td>
        </tr>)}</tbody>
      </table></TableScroll>
    </section>
    <section className="card feature-card">
      <h2>Strategy Comparison and Sensitivity · Validation Only</h2>
      <div className="list-lines">
        {result.comparison.map((row) => <div key={row.label}>{row.label}<span>{row.metrics.total_trades} trades · {inr(row.metrics.net_pnl)}</span></div>)}
        {result.sensitivity.map((row, i) => <div key={`${row.parameter}:${i}`}>{row.parameter} {row.value}<span>{inr(row.metrics.net_pnl)}</span></div>)}
      </div>
      {!!Object.keys(m.regimes).length && <p>Held-out regimes {Object.entries(m.regimes).map(([label, row]) =>
        `${label.replaceAll("_", " ")} ${row.trades} trades, ${inr(row.net)}`).join(" · ")}</p>}
    </section>
    <section className="card feature-card">
      <h2>Held-out Trades</h2>
      {trades.length ? <TableScroll label="Historical modeled trades"><table><thead><tr><th>Entry (IST)</th><th>Exit candle (IST)</th><th>Entry</th><th>Exit</th><th>Units</th><th>Charges</th><th>Net</th><th>Reason</th></tr></thead>
        <tbody>{trades.map((trade) => <tr key={trade.sequence}>
          <td>{marketTimestamp(trade.entry_at)}</td><td>{marketTimestamp(trade.exit_bar_at)}</td>
          <td>{inr(trade.entry_price)}</td><td>{inr(trade.exit_price)}</td><td>{trade.units}</td><td>{inr(trade.charges)}</td><td>{inr(trade.net)}</td><td>{trade.reason.replaceAll("_", " ")}</td>
        </tr>)}</tbody>
      </table></TableScroll> : <p>No modeled trades to show.</p>}
    </section>
    <section className="card feature-card">
      <h2>Data Quality and Reproducibility</h2>
      <p className="research-hash">Input SHA-256 <code>{result.data_fingerprint}</code></p>
      <ul>{result.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
      {!!result.excluded_sessions.length && <details><summary>{result.excluded_sessions.length} excluded dates</summary>
        <ul>{result.excluded_sessions.map((row) => <li key={row.day}>{row.day} · {row.code}</li>)}</ul>
      </details>}
    </section>
  </div>;
}
