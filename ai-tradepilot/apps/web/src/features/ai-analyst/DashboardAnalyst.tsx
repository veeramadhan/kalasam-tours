"use client";

import Link from "next/link";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";
import { ContextStamp, EvidenceSections, GenerationStatus } from "./GroundedOutput";
import { useAnalystRun } from "./useAnalystRun";

export function DashboardAnalyst() {
  const health = usePaperQuery(browserApi.analystHealth);
  const { run, report, stop } = useAnalystRun();
  return <section className="card feature-card">
    <div className="section-head"><h2>Local AI Market Analysis</h2><Link className="chip" href="/ai-analyst">Open Analyst</Link></div>
    <p className="muted-note">NIFTY 50 · 15m · Research only · {health.data?.status === "ready" ?
      "Ollama connected" : health.data || health.error ? "Ollama unavailable" : "Checking Ollama"}</p>
    <button type="button" className="chip" disabled={run.busy}
      onClick={() => void report({ index: "nifty", interval: "15m", include_drafts: false })}>Generate NIFTY analysis</button>
    {run.busy && <button type="button" className="chip" disabled={run.stopping}
      onClick={() => void stop()}>Stop generation</button>}
    <GenerationStatus {...run} />
    {run.error && <p role="alert">{run.error}</p>}
    {run.status === "fallback" && <p role="status">Deterministic fallback summary</p>}
    {run.status === "cancelled" && <p role="status">Generation stopped.</p>}
    {run.context && <ContextStamp context={run.context} />}
    {!!run.sections.length && <EvidenceSections sections={run.sections.filter(({ topic }) => ["market", "technical", "risk"].includes(topic))} />}
  </section>;
}
