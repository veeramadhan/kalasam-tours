"use client";

import { useCallback, useState, type FormEvent } from "react";
import { browserApi } from "@/lib/api-client";
import { indexes, marketIntervals, marketTimestamp } from "@/lib/market-contracts";
import type { MLScope, MLSignal } from "@/lib/ml-contracts";
import type { ResearchWindow } from "@/lib/research-contracts";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";
import { ModelEvaluation } from "./ModelEvaluation";
import { PredictionView, ResearchSignal } from "./ResearchSignal";

const date = (offset: number) => new Date(Date.now() - offset * 86400000)
  .toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

function JobLogs({ id }: { id: string }) {
  const read = useCallback((signal: AbortSignal) => browserApi.mlJob(id, signal), [id]);
  const state = usePaperQuery(read);
  return state.data ? <ul>{state.data.logs.map((row, i) => <li key={i}>{row.message}</li>)}</ul> :
    <p role="status">{state.error ?? "Loading job log…"}</p>;
}

function Inference({ scope }: { scope: MLScope }) {
  const { csrf, refresh } = usePaper();
  const [prediction, setPrediction] = useState<MLSignal>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const history = usePaperQuery(browserApi.mlPredictions);
  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const threshold = Number(new FormData(event.currentTarget).get("threshold"));
    setBusy(true);
    setPrediction(undefined);
    setMessage("");
    try {
      setPrediction(await browserApi.mlInfer(csrf, scope, Math.round(threshold * 100)));
      refresh();
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  return <div className="feature-grid">
    <ResearchSignal {...scope} />
    <section className="card feature-card">
      <h2>Research Inference</h2>
      <form className="research-form" onSubmit={run}>
        <label>Minimum probability (%)<input name="threshold" type="number" defaultValue={50} min={34} max={100} step=".01" required /></label>
        <button className="chip" disabled={busy}>Evaluate completed candle</button>
      </form>
      {message && <p role="status">{message}</p>}
      {prediction && <><p className="muted-note">Last manual check</p><PredictionView signal={prediction} /></>}
      <details><summary>Recorded research predictions</summary>
        {history.data?.length ? <ul>{history.data.slice(0, 12).map((row, i) => <li key={`${row.model_id}:${row.candle_at}:${i}`}>
          {row.candle_at && marketTimestamp(row.candle_at)} · {row.index} {row.interval} · {row.predicted}
        </li>)}</ul> : <p>{history.error ?? "No research predictions recorded."}</p>}
      </details>
    </section>
  </div>;
}

export function Signals() {
  const { csrf, refresh } = usePaper();
  const [window, setWindow] = useState<ResearchWindow>(() => ({
    index: "nifty", interval: "15m", start: date(365), end: date(1),
  }));
  const [horizon, setHorizon] = useState<MLScope["horizon"]>(3);
  const [datasetId, setDatasetId] = useState<string>();
  const [modelId, setModelId] = useState<string>();
  const [jobId, setJobId] = useState<string>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const coverageFetch = useCallback((signal: AbortSignal) => browserApi.mlCoverage(window, signal), [window]);
  const coverage = usePaperQuery(coverageFetch);
  const datasets = usePaperQuery(browserApi.mlDatasets);
  const models = usePaperQuery(browserApi.mlModels);
  const jobs = usePaperQuery(browserApi.mlJobs);
  const dataset = datasets.data?.find((row) => row.id === datasetId) ?? datasets.data?.[0];
  const model = models.data?.find((row) => row.id === modelId) ?? models.data?.[0];
  const scope = { index: window.index, interval: window.interval, horizon };
  const approved = models.data?.find((row) => row.status === "approved" && row.index === scope.index
    && row.interval === scope.interval && row.horizon === scope.horizon);

  async function apply(action: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      await action();
      refresh();
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    void apply(async () => {
      const job = await browserApi.mlPrepare(csrf, { ...window, horizon,
        threshold_bps: Number(values.get("move")), volatility_adjusted: values.has("volatility"),
      });
      setJobId(job.id);
      setMessage("Dataset job queued.");
    });
  }

  function train(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!dataset) return;
    const values = new FormData(event.currentTarget);
    void apply(async () => {
      const job = await browserApi.mlTrain(csrf, dataset.id, String(values.get("algorithm")), Number(values.get("trials")));
      setJobId(job.id);
      setMessage("Training queued. New model versions remain drafts.");
    });
  }

  return <div className="stack">
    <p className="section-intro">Underlying-index direction research. Calibrated class probabilities do not measure option profitability or grant execution permission.</p>
    <div className="feature-grid">
      <section className="card feature-card">
        <h2>Historical Training Dataset</h2>
        <form onSubmit={prepare} className="research-form">
          <label>Index<select aria-label="Research index" value={window.index} onChange={(event) => {
            const index = indexes.find(({ id }) => id === event.target.value);
            if (index) setWindow({ ...window, index: index.id });
          }}>{indexes.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Timeframe<select value={window.interval} onChange={(event) => {
            const interval = marketIntervals.find((value) => value === event.target.value);
            if (interval) setWindow({ ...window, interval });
          }}>{marketIntervals.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label>Start date<input type="date" value={window.start} onChange={(event) => setWindow({ ...window, start: event.target.value })} required /></label>
          <label>End date<input type="date" value={window.end} max={date(1)} onChange={(event) => setWindow({ ...window, end: event.target.value })} required /></label>
          <label>Prediction horizon<select value={horizon} onChange={(event) => setHorizon(event.target.value === "1" ? 1 : event.target.value === "5" ? 5 : 3)}>
            {[1, 3, 5].map((count) => <option key={count} value={count}>{count} candles</option>)}
          </select></label>
          <label>Neutral band (bps)<input name="move" type="number" min={1} max={200} defaultValue={10} required /></label>
          <label className="ml-toggle"><input name="volatility" type="checkbox" /> Adjust neutral band for past volatility</label>
          <button className="action" disabled={busy || !window.start || !window.end || window.start > window.end}>Prepare dataset</button>
        </form>
        <p role="status">{coverage.data ? `${coverage.data.complete_sessions} complete sessions · ${coverage.data.unsynced_days} unsynced dates · ${coverage.data.incomplete_days} flagged dates · ${coverage.data.missing_candles} missing candles · ${coverage.data.duplicate_candles} duplicates` :
          coverage.error ?? "Checking archive coverage…"}</p>
        <p className="muted-note">Preparation synchronizes missing dates with Upstox and excludes incomplete sessions.</p>
      </section>
      <section className="card feature-card">
        <h2>CPU Model Training</h2>
        <form onSubmit={train} className="research-form">
          <label className="research-wide">Prepared dataset<select value={dataset?.id ?? ""} onChange={(event) => setDatasetId(event.target.value)}>
            {!dataset && <option value="">No prepared datasets</option>}
            {datasets.data?.map((row) => <option key={row.id} value={row.id}>
              {row.config.index} {row.config.interval} · {row.config.horizon} bars · {row.config.start} to {row.config.end}
            </option>)}
          </select></label>
          <label>Algorithm<select name="algorithm" defaultValue="all">
            <option value="all">Compare all four</option><option value="majority">Majority baseline</option>
            <option value="logistic">Logistic + majority</option><option value="xgboost">XGBoost + baselines</option>
            <option value="lightgbm">LightGBM + baselines</option>
          </select></label>
          <label>Trials per algorithm<input name="trials" type="number" defaultValue={3} min={1} max={3} required /></label>
          <button className="action" disabled={busy || !dataset}>Train Model</button>
        </form>
        {dataset && <p className="muted-note research-hash">{dataset.coverage.eligible} labels · {dataset.coverage.complete_sessions} sessions · schema {dataset.feature_schema} · {dataset.fingerprint}</p>}
        {datasets.error && <p role="status">{datasets.error}</p>}
        <h2>Training and Dataset Jobs</h2>
        {jobs.data?.length ? <ul className="research-jobs">{jobs.data.map((job) => <li key={job.id}>
          <p>{job.kind === "ml-train" ? "Training" : "Dataset"} · {job.status} · {job.progress}%</p>
          {job.error && <p>{job.error}</p>}
          <button type="button" className="chip" onClick={() => setJobId(job.id)}>View log</button>
          {["queued", "running"].includes(job.status) && <button type="button" className="chip"
            disabled={busy || job.cancel_requested} onClick={() => void apply(() => browserApi.mlCancel(csrf, job.id))}>Cancel job</button>}
        </li>)}</ul> : <p>{jobs.error ?? (jobs.data ? "No ML jobs yet." : "Loading jobs…")}</p>}
        {jobId && <JobLogs id={jobId} />}
        {message && <p role="status">{message}</p>}
      </section>
    </div>
    <section className="card feature-card">
      <h2>Model Registry</h2>
      {model ? <form className="research-form" onSubmit={(event) => {
        event.preventDefault();
        const reason = String(new FormData(event.currentTarget).get("reason")).trim();
        if (!reason) return;
        void apply(() => browserApi.mlApproval(csrf, model.id, model.status === "approved" ? "deactivate" : "approve", reason));
      }}>
        <label className="research-wide">Model version<select value={model.id} onChange={(event) => setModelId(event.target.value)}>
          {models.data?.map((row) => <option key={row.id} value={row.id}>
            {row.algorithm} · {row.index} {row.interval} · {row.horizon} bars · {row.status} · {row.id.slice(0, 8)}
          </option>)}
        </select></label>
        <label>Approval or deactivation reason<input name="reason" required maxLength={300} /></label>
        <button className="chip" disabled={busy}>{model.status === "approved" ? "Deactivate research model" : "Approve for research inference"}</button>
        <p className="muted-note research-wide research-hash">Schema {model.feature_schema} · {marketTimestamp(model.created_at)} · checksum {model.checksum}</p>
      </form> : <p role="status">{models.error ?? (models.data ? "No trained models yet." : "Loading model registry…")}</p>}
    </section>
    <Inference key={`${scope.index}:${scope.interval}:${scope.horizon}:${approved?.id ?? ""}`} scope={scope} />
    {model && <ModelEvaluation key={model.id} model={model} />}
  </div>;
}
