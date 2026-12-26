"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";
import { ApiError, browserApi } from "@/lib/api-client";
import { indexes, marketIntervals } from "@/lib/market-contracts";
import { windowSchema, type ResearchEquity, type ResearchJob, type ResearchResult,
  type ResearchTrade, type ResearchWindow } from "@/lib/research-contracts";
import { ResearchResults } from "./ResearchResults";

const DAY = 86400000;
const isoDay = (offset: number) =>
  new Date(Date.now() - offset * DAY).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
const running = (job: ResearchJob) => job.status === "queued" || job.status === "running";
const fields = [
  ["capital", "Starting capital (₹)", 10000, 1, 1000000, ".01"],
  ["trade_risk", "Maximum planned risk (₹)", 100, 1, 1000000, ".01"],
  ["daily_loss", "Daily loss threshold (₹)", 200, 1, 1000000, ".01"],
  ["max_entries", "Entries per day", 3, 1, 3, "1"],
  ["brokerage", "Estimated brokerage per side (₹)", 0, 0, 100, ".01"],
  ["charges_bps", "Estimated statutory and transaction costs (bps)", 10, 0, 500, "1"],
  ["slippage_bps", "Adverse slippage (bps)", 2, 0, 500, "1"],
] as const;

function LoadedResult({ id }: { id: string }) {
  const [view, setView] = useState<{
    result: ResearchResult; points: ResearchEquity[]; trades: ResearchTrade[];
  }>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    Promise.all([
      browserApi.researchResult(id, signal), browserApi.researchEquity(id, signal),
      browserApi.researchTrades(id, signal),
    ]).then(([result, points, trades]) => {
      if (!signal.aborted) setView({ result, points, trades });
    }).catch((error) => {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) window.location.replace("/login");
      else setError(paperError(error));
    });
    return () => controller.abort();
  }, [id]);
  return view ? <ResearchResults id={id} {...view} /> : <p role="status">{error || "Loading backtest results…"}</p>;
}

export function StrategyLab() {
  const { csrf, refresh } = usePaper();
  const [window, setWindow] = useState<ResearchWindow>(() => ({
    index: "nifty", interval: "15m", start: isoDay(91), end: isoDay(1),
  }));
  const [mode, setMode] = useState<"index" | "options">("index");
  const [slug, setSlug] = useState("ema");
  const [selected, setSelected] = useState<string>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const strategies = usePaperQuery(browserApi.researchStrategies);
  const jobs = usePaperQuery(browserApi.researchJobs);
  const coverageRequest = useCallback((signal: AbortSignal) => browserApi.researchCoverage(window, signal), [window]);
  const coverage = usePaperQuery(coverageRequest);
  const strategy = strategies.data?.find((item) => item.slug === slug);
  const activeJob = jobs.data?.find((job) => job.id === selected)
    ?? (selected === undefined ? jobs.data?.find((job) => job.kind === "backtest") : undefined);
  const current = coverage.data && coverage.data.window.index === window.index
    && coverage.data.window.interval === window.interval && coverage.data.window.start === window.start
    && coverage.data.window.end === window.end ? coverage.data : undefined;
  const complete = current?.complete_days ?? 0;
  const valid = windowSchema.safeParse(window).success && window.start <= window.end;
  const blocked = mode === "options" || !strategy?.index_supported;
  const warnings = current?.days.filter((row) => !["complete", "closed"].includes(row.status)
    || row.duplicates || row.invalid || row.conflicts) ?? [];

  async function apply(action: () => Promise<unknown>) {
    if (busy) return;
    setMessage("");
    setBusy(true);
    try {
      await action();
      refresh();
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (blocked) return;
    const form = new FormData(event.currentTarget);
    const field = (name: string) => String(form.get(name));
    const parameters = {
      stop_atr: field("stop_atr"), target_r: field("target_r") || null,
      opening_bars: Number(field("opening_bars")), rsi_threshold: Number(field("rsi_threshold")),
    };
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
    void apply(async () => {
      if (action === "save") {
        await browserApi.saveResearchParameters(csrf, slug, parameters);
        setMessage("Strategy parameters saved.");
        return;
      }
      if (!valid || complete < 10) return;
      const job = await browserApi.createBacktest(csrf, {
        ...window, strategy: slug, mode, parameters,
        capital: field("capital"), trade_risk: field("trade_risk"), daily_loss: field("daily_loss"),
        max_entries: Number(field("max_entries")), brokerage: field("brokerage"),
        charges_bps: Number(field("charges_bps")), slippage_bps: Number(field("slippage_bps")),
      });
      setSelected(job.id);
      setMessage("Backtest queued.");
    });
  }

  return <div className="stack">
    <p className="section-intro">Research completed Upstox index candles with modeled fills and a separate simulated balance.</p>
    <div className="feature-grid">
      <section className="card feature-card">
        <h2>Strategy Configuration</h2>
        <form className="research-form" onSubmit={submit}>
          <label>Research mode<select aria-label="Research mode" value={mode} onChange={(event) => setMode(event.target.value === "options" ? "options" : "index")}>
            <option value="index">Underlying-index research</option><option value="options">Options backtest</option>
          </select></label>
          <label>Index<select value={window.index} onChange={(event) => {
            const match = indexes.find((item) => item.id === event.target.value);
            if (match) setWindow({ ...window, index: match.id });
          }}>{indexes.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Timeframe<select value={window.interval} onChange={(event) => {
            const value = marketIntervals.find((item) => item === event.target.value);
            if (value) setWindow({ ...window, interval: value });
          }}>{marketIntervals.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label>Strategy<select value={slug} onChange={(event) => setSlug(event.target.value)}>
            {strategies.data?.map(({ slug, name }) => <option key={slug} value={slug}>{name}</option>)}
          </select></label>
          <label>Start date<input type="date" value={window.start} onChange={(event) => setWindow({ ...window, start: event.target.value })} required /></label>
          <label>End date<input type="date" value={window.end} max={isoDay(1)} onChange={(event) => setWindow({ ...window, end: event.target.value })} required /></label>
          {fields.map(([name, label, value, min, max, step]) => <label key={name}>{label}
            <input name={name} type="number" defaultValue={value} min={min} max={max} step={step} required />
          </label>)}
          {strategy && <fieldset key={strategy.slug} className="research-form research-parameters">
            <legend>Strategy parameters</legend>
            <label>Stop distance (ATR)<input name="stop_atr" type="number" min=".25" max="5" step=".01" defaultValue={strategy.parameters.stop_atr} required /></label>
            <label>Target (risk multiple)<input name="target_r" type="number" min=".5" max="10" step=".01" defaultValue={strategy.parameters.target_r ?? ""} /></label>
            {slug === "opening-range" ? <label>Opening bars<input name="opening_bars" type="number" min="1" max="5" defaultValue={strategy.parameters.opening_bars} required /></label>
              : <input name="opening_bars" type="hidden" value={strategy.parameters.opening_bars} />}
            {slug === "mean-reversion" ? <label>RSI threshold<input name="rsi_threshold" type="number" min="15" max="45" defaultValue={strategy.parameters.rsi_threshold} required /></label>
              : <input name="rsi_threshold" type="hidden" value={strategy.parameters.rsi_threshold} />}
          </fieldset>}
          <div className="chart-toolbar research-wide">
            <button type="submit" className="action" value="run" disabled={busy || !valid || blocked || complete < 10}>Run Backtest</button>
            <button type="submit" className="chip" value="save" disabled={busy || blocked}>Save strategy parameters</button>
          </div>
        </form>
        {mode === "options" && <p role="status">Options P&L is unavailable. This Upstox token cannot access expired option contracts, premiums, or dated lot sizes.</p>}
        {mode === "index" && slug === "vwap" && <p role="status">VWAP is unavailable for these index candles, which lack genuine traded volume.</p>}
        {strategy && <p className="muted-note">{strategy.entry}. Exit when {strategy.exit.toLowerCase()}. Requires {strategy.requires.toLowerCase()}.</p>}
        {strategies.error && <p role="status">{strategies.error}</p>}
      </section>
      <div className="stack">
        <section className="card feature-card">
          <h2>Historical Data Availability</h2>
          <p role="status">{!valid ? "Enter a valid historical date range." : coverage.error ?? (!current ? "Checking coverage…" :
            `${complete} complete sessions · ${current.stored_bars} stored candles`)}</p>
          <p className="muted-note">Backtests require ten complete sessions. Incomplete sessions are excluded.</p>
          <button className="chip" type="button" disabled={busy || !valid || mode === "options"}
            onClick={() => void apply(async () => {
              await browserApi.syncHistory(csrf, window);
              setMessage("History synchronization queued.");
            })}>Synchronize history</button>
          {!!warnings.length && <details><summary>{warnings.length} dates with coverage warnings</summary>
            <ul>{warnings.map((row) => <li key={row.day}>{row.day} · {row.status.replaceAll("_", " ")}
              {row.missing ? ` · ${row.missing} missing` : ""}{row.duplicates ? ` · ${row.duplicates} duplicate` : ""}
              {row.invalid ? ` · ${row.invalid} invalid` : ""}{row.conflicts ? ` · ${row.conflicts} conflicting` : ""}
            </li>)}</ul>
          </details>}
        </section>
        <section className="card feature-card">
          <h2>Research Jobs</h2>
          {jobs.data?.length ? <ul className="research-jobs">{jobs.data.map((job) => <li key={job.id}>
            <p>{job.kind === "sync" ? "History sync" : String(job.config.strategy)} · {job.config.index} · {job.status}
              {running(job) && ` · ${job.progress}%`}</p>
            {job.error && <p className="muted-note">{job.error}</p>}
            {running(job) && <button type="button" className="chip" disabled={busy || job.cancel_requested}
              onClick={() => void apply(() => browserApi.cancelResearch(csrf, job.id))}>
              {job.cancel_requested ? "Cancellation requested" : "Cancel job"}</button>}
            {job.kind === "backtest" && job.status === "completed" && <button type="button" className="chip"
              aria-pressed={activeJob?.id === job.id} onClick={() => setSelected(job.id)}>View results</button>}
          </li>)}</ul> : <p role="status">{jobs.error ?? (jobs.data ? "No research jobs yet." : "Loading jobs…")}</p>}
          {message && <p role="status">{message}</p>}
        </section>
      </div>
    </div>
    {activeJob?.status === "completed" && <LoadedResult id={activeJob.id} key={activeJob.id} />}
  </div>;
}
