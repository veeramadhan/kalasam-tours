"use client";

import { useCallback, useState } from "react";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";
import { classifications, universes, type ScannerConfiguration, type Stock } from "@/lib/scanner-contracts";

const universeLabels: Record<ScannerConfiguration["universe"], string> = {
  nifty50: "NIFTY 50", nifty100: "NIFTY 100", nifty200: "NIFTY 200",
  nifty500: "NIFTY 500", nse: "Eligible NSE equities", watchlist: "Custom watchlist",
};
const label = (value: string) => value.replaceAll("_", " ");
const stamp = (value?: string | null) => value ? new Date(value).toLocaleString("en-IN", {
  timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short",
}) + " IST" : "—";

function Configuration({ configuration }: { configuration: ScannerConfiguration }) {
  const { csrf, refresh } = usePaper();
  const [form, setForm] = useState(configuration);
  const [symbols, setSymbols] = useState(configuration.watchlist.join(", "));
  const [feedback, setFeedback] = useState("");
  const [saving, setSaving] = useState(false);
  return <section className="card feature-card">
    <h2>Universe configuration</h2>
    <form className="scanner-form" onSubmit={async (event) => {
      event.preventDefault();
      setSaving(true);
      setFeedback("");
      try {
        await browserApi.scannerConfigure(csrf, { ...form, watchlist: symbols.split(/[,\s]+/).filter(Boolean) });
        setFeedback("Saved for the next scan.");
        refresh();
      } catch (error) {
        setFeedback(paperError(error));
      } finally {
        setSaving(false);
      }
    }}>
      <label>Universe<select value={form.universe} onChange={(event) =>
        setForm({ ...form, universe: event.target.value as ScannerConfiguration["universe"] })}>
        {universes.map((universe) => <option key={universe} value={universe}>{universeLabels[universe]}</option>)}
      </select></label>
      <label>Watchlist symbols<input value={symbols} onChange={(event) => setSymbols(event.target.value)}
        placeholder="Enter comma-separated NSE symbols" /></label>
      <label>Ranking threshold<input type="number" min={50} max={100} required value={form.threshold}
        onChange={(event) => setForm({ ...form, threshold: event.target.valueAsNumber })} /></label>
      <label>Alert threshold<input type="number" min={50} max={100} required value={form.alert_threshold}
        onChange={(event) => setForm({ ...form, alert_threshold: event.target.valueAsNumber })} /></label>
      <button className="btn primary" disabled={saving}>{saving ? "Saving…" : "Save configuration"}</button>
    </form>
    {feedback && <p role="status">{feedback}</p>}
  </section>;
}

function StockDetails({ stock }: { stock: Stock }) {
  return <section className="card feature-card">
    <h2>{stock.symbol} · {stock.name}</h2>
    <p>{stock.key} · {label(stock.classification)} · score {stock.score}/100</p>
    {stock.reason && <p>{label(stock.reason)}</p>}
    {stock.evidence && <dl className="agent-details">
      {Object.entries(stock.evidence).map(([key, value]) => <div key={key}>
        <dt>{label(key)}</dt>
        <dd>{value !== null && typeof value === "object" ? JSON.stringify(value) : String(value ?? "—")}</dd>
      </div>)}
    </dl>}
    {stock.components && <dl className="agent-details">
      {Object.entries(stock.components).map(([key, value]) => <div key={key}>
        <dt>{label(key)} points</dt><dd>{value}</dd>
      </div>)}
    </dl>}
  </section>;
}

export function StockScanner() {
  const query = usePaperQuery(browserApi.scanner, 30000);
  const { refresh } = usePaper();
  const [search, setSearch] = useState("");
  const [direction, setDirection] = useState("");
  const [sector, setSector] = useState("");
  const [selected, setSelected] = useState("");
  const readSignals = useCallback(
    (signal: AbortSignal) => browserApi.scannerSignals(signal, selected || undefined), [selected],
  );
  const history = usePaperQuery(readSignals, 60000);
  const state = query.data;
  const latest = state?.latest;
  const stocks = latest?.stocks ?? [];
  const stock = stocks.find((row) => row.key === selected);
  const rows = stocks.filter((row) =>
    (!direction || row.classification === direction) && (!sector || row.sector === sector) &&
    `${row.symbol} ${row.name}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <div className="scanner-page">
    <header className="scanner-heading">
      <p>Completed NSE 15-minute candles. Research scores are out of 100.</p>
      <button className="btn scanner-refresh" onClick={refresh}>Refresh</button>
    </header>
    {query.error && <p role="alert">{query.error}</p>}
    {!state && !query.error && <p>Loading scanner…</p>}
    {state && <>
      <section className="card feature-card">
        <h2>Scanner status</h2>
        <dl className="agent-details">
          <div><dt>Heartbeat</dt><dd>{stamp(state.worker?.heartbeat)}</dd></div>
          <div><dt>Last successful scan</dt><dd>{stamp(state.last_success)}</dd></div>
          <div><dt>Worker</dt><dd>{state.heartbeat_overdue ? "Heartbeat overdue" : label(state.worker?.status ?? "Awaiting first scan")}</dd></div>
          <div><dt>Coverage</dt><dd>{latest ? `${latest.scanned} of ${latest.total}` : "—"}</dd></div>
          {classifications.map((item) => <div key={item}><dt>{label(item)}</dt>
            <dd>{stocks.filter((r) => r.classification === item).length}</dd></div>)}
          <div><dt>Verified spreads</dt><dd>{latest?.quotes_verified ?? "—"}</dd></div>
          <div><dt>Failed</dt><dd>{latest?.failed ?? "—"}</dd></div>
          <div><dt>Stale</dt><dd>{latest?.stale ?? "—"}</dd></div>
        </dl>
        {latest?.quote_error && <p role="status">Quote data unavailable · {label(latest.quote_error)}</p>}
        {latest?.benchmark_error && <p role="status">Benchmark unavailable · {label(latest.benchmark_error)}</p>}
        {!!latest?.unresolved.length && <p role="status">Unresolved watchlist symbols · {latest.unresolved.join(", ")}</p>}
      </section>
      {latest && <>
        <section className="card feature-card">
          <h2>Sector heatmap</h2>
          <div className="scanner-heatmap">{Object.entries(latest.sectors).map(([name, change]) =>
            <button aria-pressed={sector === name} data-tone={change >= 0 ? "up" : "down"} key={name}
              onClick={() => setSector(sector === name ? "" : name)}>{name} · {change.toFixed(2)}%</button>)}</div>
          {!Object.keys(latest.sectors).length && <p>Awaiting enough verified stocks per industry.</p>}
        </section>
        <section className="card feature-card">
          <h2>Ranked stocks · {universeLabels[latest.universe]}</h2>
          <div className="scanner-form">
            <label>Search stocks<input value={search} onChange={(event) => setSearch(event.target.value)} /></label>
            <label>Direction<select value={direction} onChange={(event) => setDirection(event.target.value)}>
              <option value="">All directions</option>
              {classifications.map((item) => <option key={item} value={item}>{label(item)}</option>)}
            </select></label>
            <label>Industry<select value={sector} onChange={(event) => setSector(event.target.value)}>
              <option value="">All industries</option>
              {[...new Set(stocks.flatMap((row) => row.sector ? [row.sector] : []))].sort().map(
                (name) => <option key={name} value={name}>{name}</option>)}
            </select></label>
          </div>
          <ul className="scanner-results">{rows.map((row) => <li key={row.key}>
            <button aria-pressed={row.key === selected} onClick={() => setSelected(row.key)}>
              <strong>{row.symbol}</strong> <span>{label(row.classification)}</span> <b>{row.score}</b>
            </button></li>)}</ul>
          {!rows.length && <p>No stocks match the selected filters.</p>}
        </section>
        {stock && <StockDetails stock={stock} />}
      </>}
      <section className="card feature-card">
        <h2>Signal history{stock && ` · ${stock.symbol}`}</h2>
        {history.error && <p role="alert">{history.error}</p>}
        <ul className="scanner-history">{history.data?.map((signal) => <li key={`${signal.instrument_key}:${signal.timestamp}`}>
          <strong>{signal.symbol} · {signal.direction} · {signal.score}/100</strong>
          <span>{stamp(signal.timestamp)} · {signal.strategy}</span>
          <span>Entry {signal.entry_zone.join("–")} · stop {signal.stop_loss} · target {signal.target} · R/R {signal.risk_reward}</span>
          <span>Expires {stamp(signal.expiry)} · {signal.invalidation}</span>
        </li>)}</ul>
        {!history.data?.length && !history.error && <p>No research signals recorded.</p>}
      </section>
      <section className="card feature-card">
        <h2>Next-session watchlist</h2>
        <p>{state.watchlist.join(", ") || "Available after the first closing report."}</p>
      </section>
      <Configuration configuration={state.configuration} />
    </>}
  </div>;
}
