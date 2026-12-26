"use client";

import { useState, type FormEvent } from "react";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import { formatPaperMoney } from "@/lib/paper-account";
import type { Risk } from "@/lib/paper-contracts";
import { KillControl } from "@/features/paper-trading/KillControl";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";

const parameters = [
  ["spread_bps", "Maximum spread (bps)", 1, 5000, 1],
  ["freshness_seconds", "Depth freshness (seconds)", 1, 30, 1],
  ["slippage_ticks", "Adverse slippage (ticks)", 1, 20, 1],
  ["brokerage", "Estimated brokerage (₹)", 0, 100, 0.01],
  ["statutory_bps", "Estimated statutory charges (bps)", 0, 500, 1],
  ["transaction_bps", "Estimated transaction charges (bps)", 0, 500, 1],
] as const;

function ExecutionSettings({ risk }: { risk: Risk }) {
  const { csrf, refresh } = usePaper();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const body = Object.fromEntries(parameters.map(([field]) => [field,
      field === "brokerage" ? String(form.get(field)) : Number(form.get(field))]));
    setBusy(true);
    try {
      await browserApi.updatePaperRisk(csrf, body);
      refresh();
      setMessage("Server execution settings saved.");
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  return <form onSubmit={save} className="stack">
    <fieldset className="paper-fields" disabled={busy}>
      {parameters.map(([field, label, min, max, step]) =>
        <label key={field}>{label}<input name={field} type="number" min={min} max={max} step={step} defaultValue={risk[field]} required /></label>)}
      <button className="action">Save execution settings</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
  </form>;
}

export function RiskSettings() {
  const settings = usePaperQuery(browserApi.paperRisk);
  const summary = usePaperQuery(browserApi.summary);
  const events = usePaperQuery(browserApi.paperEvents);
  const limits = settings.data;

  return <div className="feature-grid">
    <section className="card feature-card">
      <h2>Server Risk Limits</h2>
      {limits ? <div className="list-lines">
        <div>Maximum planned risk <span>{formatPaperMoney(limits.max_trade_risk)}</span></div>
        <div>Daily loss threshold <span>{formatPaperMoney(limits.daily_loss_threshold)}</span></div>
        <div>Remaining daily risk <span>{formatPaperMoney(summary.data?.remaining_daily_risk)}</span></div>
        <div>Maximum entries per day <span>{limits.max_daily_entries}</span></div>
        <div>Maximum open positions <span>{limits.max_open_positions}</span></div>
        <div>Automatic entries <span>Disabled</span></div>
      </div> : <p role="status">{settings.error ?? "Loading risk limits…"}</p>}
      <p className="muted-note">Stops and daily thresholds can be exceeded during gaps, illiquidity, or missing executable depth.</p>
      {limits && <ExecutionSettings risk={limits} />}
    </section>
    <KillControl />
    <section className="card feature-card wide">
      <h2>Risk and Execution Events</h2>
      {events.data?.length ? <ul>{events.data.map((event) =>
        <li key={event.id}>{marketTimestamp(event.created_at)} · {event.category} · {event.code} · {event.detail}</li>)}</ul>
        : <p role="status">{events.error ?? (events.data ? "No risk events recorded." : "Loading events…")}</p>}
    </section>
  </div>;
}
