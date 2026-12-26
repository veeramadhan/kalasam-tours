"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";
import type { AnalystContext, AnalystScope } from "@/lib/analyst-contracts";
import { indexes, marketIntervals, marketTimestamp } from "@/lib/market-contracts";
import { AnalystMarkdown, ContextStamp, EvidenceSections, GenerationStatus } from "./GroundedOutput";
import { useAnalystRun } from "./useAnalystRun";

const suggestions = [
  "Explain today's NIFTY trend.",
  "What are the current support and resistance levels?",
  "Why is paper execution blocked?",
  "Compare the four ML models.",
  "Explain the opening-range breakout strategy.",
  "What are the current market risks?",
  "Why did my historical strategy lose money?",
];

function ConversationMessages({ id }: { id: string }) {
  const query = useCallback((signal: AbortSignal) => browserApi.analystMessages(id, signal), [id]);
  const state = usePaperQuery(query);
  if (!state.data?.length) return <p role="status">{state.error ?? (state.data ? "No messages yet." : "Loading messages…")}</p>;
  return <div className="analyst-thread">{state.data.map((message) => <article key={message.id} className={`analyst-message ${message.role}`}>
    <p className="muted-note">{message.role === "user" ? "You" : message.metadata.status === "fallback"
      ? "Deterministic summary" : "Local analyst"} · {marketTimestamp(message.created_at)}</p>
    {message.metadata.timing?.generation_ms !== undefined &&
      <p className="muted-note">Response generation took {(message.metadata.timing.generation_ms / 1000).toFixed(1)} s.</p>}
    {message.role === "assistant" && message.metadata.sections ? <EvidenceSections sections={message.metadata.sections} />
      : message.role === "assistant" ? <AnalystMarkdown text={message.content} /> : <p>{message.content}</p>}
  </article>)}</div>;
}

export function Analyst() {
  const { csrf, refresh } = usePaper();
  const health = usePaperQuery(browserApi.analystHealth);
  const conversations = usePaperQuery(browserApi.analystConversations);
  const [thread, setThread] = useState<string | null>();
  const selected = thread === undefined ? conversations.data?.[0]?.id : thread;
  const [scope, setScope] = useState<AnalystScope>({ index: "nifty", interval: "15m", include_drafts: false });
  const [question, setQuestion] = useState("");
  const [preview, setPreview] = useState<AnalystContext>();
  const [previewLoading, setPreviewLoading] = useState(false);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [mode, setMode] = useState<"chat" | "report">("chat");
  const latestPreview = useRef<AbortController | undefined>(undefined);
  const { run, stop, chat, report } = useAnalystRun();
  const busy = pending || run.busy;
  useEffect(() => () => latestPreview.current?.abort(), []);
  const localModels = health.data?.models ?? [];
  const model = scope.model && localModels.includes(scope.model) ? scope.model :
    localModels.includes(health.data?.default ?? "") ? health.data?.default : localModels[0];

  async function action(work: () => Promise<void>) {
    setNotice("");
    setPending(true);
    try { await work(); }
    catch (error) { setNotice(paperError(error)); }
    finally { setPending(false); }
  }

  async function create(title = "Market research") {
    const row = await browserApi.createAnalystConversation(csrf, title);
    setThread(row.id);
    refresh();
    return row.id;
  }

  function change(next: AnalystScope) {
    latestPreview.current?.abort();
    setPreview(undefined);
    setScope(next);
  }

  function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    setMode("chat");
    void action(async () => {
      const id = selected ?? await create(text.slice(0, 80));
      setQuestion("");
      const draftComparison = /\b(compare|draft|held[- ]out)\b/i.test(text)
        && /\b(models?|xgboost|lightgbm|baseline)\b/i.test(text);
      await chat(id, { ...scope, model, include_drafts: scope.include_drafts || draftComparison }, text);
    });
  }

  return <div className="stack">
    <p className="section-intro">Research only · Local Ollama explains cited backend observations.</p>
    <div className="feature-grid analyst-layout">
      <aside className="card feature-card analyst-settings">
        <h2>Conversations</h2>
        <button className="chip" type="button" disabled={busy}
          onClick={() => void action(async () => { await create(); })}>New conversation</button>
        <ul className="analyst-conversations">
          {conversations.data?.map((row) => <li key={row.id}>
            <button className="chip" type="button" disabled={busy} aria-pressed={selected === row.id}
              onClick={() => setThread(row.id)}>{row.title}</button>
          </li>)}
        </ul>
        {selected && <button type="button" className="chip danger" disabled={busy}
          onClick={() => {
            if (!window.confirm("Delete this conversation and its messages?")) return;
            void action(async () => {
              await browserApi.deleteAnalystConversation(csrf, selected);
              setThread(null);
              refresh();
            });
          }}>Delete conversation</button>}
        {conversations.error && <p role="status">{conversations.error}</p>}
        <h2>Grounding Scope</h2>
        <div className="research-form">
          <label>Index<select disabled={busy} value={scope.index} onChange={(event) => {
            const index = indexes.find(({ id }) => id === event.target.value);
            if (index) change({ ...scope, index: index.id });
          }}>{indexes.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Timeframe<select disabled={busy} value={scope.interval} onChange={(event) => {
            const interval = marketIntervals.find((value) => value === event.target.value);
            if (interval) change({ ...scope, interval });
          }}>{marketIntervals.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label>Local model<select disabled={busy || !localModels.length} value={model ?? ""}
            onChange={(event) => change({ ...scope, model: event.target.value })}>
            {!localModels.length && <option value="">No local model available</option>}
            {localModels.map((name) => <option key={name}>{name}</option>)}
          </select></label>
          <label className="ml-toggle"><input type="checkbox" disabled={busy} checked={scope.include_drafts}
            onChange={(event) => change({ ...scope, include_drafts: event.target.checked })} />
            Include draft evaluations for comparison</label>
        </div>
        <p className="muted-note">Grounding covers {indexes.find(({ id }) => id === scope.index)?.label} only.
          Select the other index for a separate analysis. Cross-index comparisons are unavailable.</p>
        <p aria-live="polite">{health.data?.status === "ready" ? "Ollama connected" :
          health.data?.status === "no_models" ? "Ollama connected · No installed model" :
          health.data || health.error ? "Ollama unavailable · Deterministic fallback available" : "Checking Ollama…"}</p>
        <button type="button" className="chip" disabled={busy} onClick={() => {
          setPreview(undefined);
          setPreviewLoading(true);
          void action(async () => {
            latestPreview.current?.abort();
            latestPreview.current = new AbortController();
            try { setPreview(await browserApi.analystContext(scope, latestPreview.current.signal)); }
            finally { setPreviewLoading(false); }
          });
        }}>Preview market context</button>
        {previewLoading && <p role="status">Loading market context…</p>}
      </aside>
      <section className="card feature-card">
        <h2>AI Market Analyst</h2>
        <div className="analyst-suggestions">
          {suggestions.map((text) => <button type="button" key={text} className="chip" disabled={busy}
            onClick={() => {
              setQuestion(text);
              if (text.includes("four ML models")) change({ ...scope, include_drafts: true });
            }}>{text}</button>)}
        </div>
        {selected ? <ConversationMessages key={selected} id={selected} /> : <p>Ask a question to start a conversation.</p>}
        <form className="analyst-form" onSubmit={ask}>
          <label>Research question<textarea value={question} maxLength={750} rows={3}
            onChange={(event) => setQuestion(event.target.value)} disabled={busy} required /></label>
          <div className="chart-toolbar">
            <button className="action" disabled={busy || !question.trim()}>Send question</button>
            <button className="chip" type="button" disabled={busy}
              onClick={() => { setMode("report"); void report({ ...scope, model }); }}>Generate market report</button>
            {run.busy && <button className="chip danger" type="button" disabled={run.stopping}
              onClick={() => void stop()}>{run.stopping ? "Stopping…" : "Stop generation"}</button>}
          </div>
        </form>
        <GenerationStatus {...run} />
        {run.error && <p role="alert">{run.error}</p>}
        {notice && <p role="status">{notice}</p>}
        {run.status === "cancelled" && <p role="status">Generation stopped.</p>}
        {run.status === "fallback" && <p role="status">Deterministic fallback · {run.reason?.replaceAll("_", " ")}</p>}
        {run.context && <ContextStamp context={run.context} />}
        {(run.busy || mode === "report") && !!run.sections.length && <EvidenceSections sections={run.sections} />}
      </section>
    </div>
    {preview && <section className="card feature-card">
      <h2>Market Context Preview</h2><ContextStamp context={preview} />
      <ul className="analyst-context">{preview.facts.map((row) =>
        <li key={row.id}><p>{row.text}</p><span>{row.source} · {row.as_of ?? "timestamp unavailable"}</span></li>)}</ul>
    </section>}
  </div>;
}
