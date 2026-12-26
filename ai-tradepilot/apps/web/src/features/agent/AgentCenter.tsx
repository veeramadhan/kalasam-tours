"use client";

import { useState } from "react";
import Link from "next/link";
import { browserApi } from "@/lib/api-client";
import { indexes } from "@/lib/market-contracts";
import type { AgentConfig, AgentFeed, DailyCloudCoverage } from "@/lib/agent-contracts";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";

const signals = (signal: AbortSignal) => browserApi.agentHistory("signal", signal);
const reports = (signal: AbortSignal) => browserApi.agentHistory("report", signal);
const feeds: Record<AgentFeed, (signal: AbortSignal) => ReturnType<typeof signals>> = {
  signal: signals,
  report: reports,
  job: (signal) => browserApi.agentHistory("job", signal),
  notification: (signal) => browserApi.agentHistory("notification", signal),
  activity: (signal) => browserApi.agentHistory("activity", signal),
};
const strategies = ["ema", "opening-range", "mean-reversion", "previous-day", "vwap"];
const label = (value: string) => value.replaceAll("_", " ");
const dateTime = (value?: string | null) => value ? new Date(value).toLocaleString("en-IN", {
  timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium",
}) + " IST" : "—";

function Value({ value }: { value: unknown }) {
  if (value == null) return <>—</>;
  if (typeof value === "object") return <pre className="agent-value">{JSON.stringify(value, null, 2)}</pre>;
  return <>{typeof value === "string" ? label(value) : String(value)}</>;
}

function Details({ data }: { data: Record<string, unknown> }) {
  return <dl className="agent-details">{Object.entries(data).map(([key, value]) =>
    <div key={key}><dt>{label(key)}</dt><dd><Value value={value} /></dd></div>
  )}</dl>;
}

function History({ kind, title }: { kind: AgentFeed; title: string }) {
  const query = usePaperQuery(feeds[kind]);
  const { csrf, refresh } = usePaper();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function update(id: string) {
    setBusy(true);
    setError("");
    try {
      await (kind === "notification" ? browserApi.agentRead(csrf, id) : browserApi.agentCancel(csrf, id));
      refresh();
    } catch (error) {
      setError(paperError(error));
    } finally {
      setBusy(false);
    }
  }
  return <section className="card feature-card">
    <h2>{title}</h2>
    {(error || query.error) && <p role="alert">{error || query.error}</p>}
    {!query.data && !query.error && <p>Loading…</p>}
    {query.data?.length === 0 && <p>No records yet.</p>}
    {query.data?.map((item) => <details key={item.id}>
      <summary>{String(item.payload.message ?? item.key)} · {dateTime(item.created_at)}
        {kind === "notification" && !item.read ? " · Unread" : ""}</summary>
      <Details data={item.payload} />
      {((kind === "notification" && !item.read) || (kind === "job" && !item.payload.cancel_requested &&
        ["pending", "queued", "running"].includes(String(item.payload.state)))) &&
        <button className="btn" disabled={busy} onClick={() => void update(item.id)}>
          {kind === "notification" ? "Mark read" : "Cancel"}
        </button>}
    </details>)}
  </section>;
}

export function AgentOverview() {
  const status = usePaperQuery(browserApi.agentStatus);
  const journal = usePaperQuery(signals);
  const daily = usePaperQuery(reports);
  const latest = journal.data?.[0];
  const report = daily.data?.[0];
  return <section className="card feature-card">
    <h2>Research Agent</h2>
    <p>{status.error ?? label(status.data?.state ?? "Loading")}</p>
    <p>Last cycle {dateTime(status.data?.last_cycle)}</p>
    <p>Market data {label(status.data?.freshness ?? "unknown")} · Automatic entries disabled</p>
    {status.data?.rejection && <p>Execution blocked · {label(status.data.rejection)}</p>}
    {latest && <p>Latest candidate · {latest.key}</p>}
    {report && <p>Latest daily report · {report.key} · {String(report.payload.candidates)} candidates</p>}
    <Link href="/agent">Open Agent Control Center</Link>
  </section>;
}

function CloudCoverage({ coverage }: { coverage: DailyCloudCoverage }) {
  const { research, telegram } = coverage;
  return <section className="card feature-card">
    <h2>Cloud coverage · {coverage.date} IST</h2>
    {!coverage.calendar_verified && <p>Waiting for a verified NSE calendar.</p>}
    {research && telegram && (research.session_total === 0
      ? <p>No NSE session scheduled.</p>
      : <Details data={{
          "Index slots completed / due": `${research.completed} / ${research.expected}`,
          "Index slots in session": research.session_total,
          "On time": research.on_time, "Late": research.late,
          "Missed": research.missed, "Recovered": research.recovered,
          "Telegram sent / due": `${telegram.sent} / ${telegram.expected}`,
          "Telegram failed": telegram.failed, "Pending": telegram.pending,
          "Missing": telegram.missing, "Delayed": telegram.delayed,
          "Longest delivery delay": telegram.max_delay_seconds == null
            ? null : `${Math.round(telegram.max_delay_seconds / 60)} min`,
          "Daily notification coverage": telegram.coverage_percent == null
            ? null : `${telegram.coverage_percent}%`,
        }} />)}
  </section>;
}

function TelegramNotifications() {
  const { csrf, refresh } = usePaper();
  const { data, error } = usePaperQuery(browserApi.telegramStatus);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [deliveryError, setDeliveryError] = useState("");

  async function sendTest() {
    setPending(true);
    setNotice("");
    setDeliveryError("");
    try {
      await browserApi.telegramTest(csrf);
      setNotice("Test queued. Check delivery history for the result.");
      refresh();
    } catch (failure) {
      setDeliveryError(paperError(failure));
    } finally {
      setPending(false);
    }
  }

  return <section className="card feature-card">
    <h2>Telegram Notifications</h2>
    {(error || deliveryError) && <p role="alert">{error || deliveryError}</p>}
    {!data && !error && <p role="status">Loading Telegram status…</p>}
    {data && <>
      <Details data={{
        "Notifications": data.enabled ? "Enabled" : "Disabled",
        "Connection": data.health, "Last delivery": dateTime(data.last_delivery),
        "Next update": dateTime(data.next_update), "Sent": data.sent, "Failed": data.failed,
      }} />
      <button type="button" className="btn" disabled={!data.enabled || pending} onClick={() => void sendTest()}>
        {pending ? "Queuing test…" : "Send Test Notification"}
      </button>
      {notice && <p role="status">{notice}</p>}
      <h3>Recent deliveries</h3>
      {data.history.length === 0 ? <p>No deliveries yet.</p> : data.history.map((item) =>
        <details key={item.id}>
          <summary>{label(item.kind)} · {label(item.status)} · {dateTime(item.created_at)}</summary>
          <Details data={{ "Attempts": item.attempts, "Delivered": dateTime(item.delivered_at), "Error": item.error }} />
        </details>
      )}
    </>}
  </section>;
}

export function AgentCenter() {
  const { csrf, refresh } = usePaper();
  const query = usePaperQuery(browserApi.agentStatus);
  const permission = usePaperQuery(browserApi.agentPermission);
  const health = usePaperQuery(browserApi.agentHealth);
  const shadow = usePaperQuery(browserApi.agentShadow);
  const unread = usePaperQuery(browserApi.agentUnread);
  const [draft, setDraft] = useState<AgentConfig>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const data = query.data;
  const config = draft ?? data?.config;

  async function mutate(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setDraft(undefined);
      refresh();
    } catch (error) {
      setError(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <section className="card feature-card">
      <h2>RESEARCH MODE — AUTOMATIC EXECUTION DISABLED</h2>
      {(error || query.error) && <p role="alert">{error || query.error}</p>}
      <p role="status">{label(data?.state ?? (query.error ? "Status unavailable" : "Loading Agent status…"))}</p>
      <div className="agent-actions">
        {(["start", "pause", "stop"] as const).map((action) =>
          <button className="btn" key={action} disabled={!data || busy || !!draft ||
            (action === "start" && data.mode === "running") ||
            (action === "pause" && data.mode !== "running") ||
            (action === "stop" && data.mode === "disabled")}
            onClick={() => void mutate(() => browserApi.agentControl(csrf, action))}>
            {action === "start" ? "Start research monitoring" : action === "pause" ? "Pause" : "Stop"}
          </button>
        )}
      </div>
      {data && <Details data={{
        "Market session": data.session,
        [data.scheduled ? "Next expected cloud cycle" : "Next task"]: dateTime(data.next_task),
        ...(data.scheduled
          ? {
              "Cloud worker health": data.health, "Last worker check": dateTime(data.heartbeat),
              "Last successful cloud execution": dateTime(data.last_successful_cycle),
            }
          : { "Last heartbeat": dateTime(data.heartbeat) }),
        "Last cycle": dateTime(data.last_cycle),
        "Last candle": dateTime(data.last_candle), "Freshness": data.freshness,
        "Feed": data.stream, "Consecutive failures": data.failures, "Last error": data.error,
        "Options observations": data.options,
      }} />}
      {indexes.map(({ id, label: name }) => {
        const candle = data?.candle_statuses?.[id];
        return candle && <Details key={id} data={{
          [`${name} · ${data.config.interval}`]: candle.freshness,
          "Candle start": dateTime(candle.start), "Candle completion": dateTime(candle.completed),
          "Expected completion": dateTime(candle.expected),
          ...(candle.error ? { "Candle error": candle.error } : {}),
        }} />;
      })}
    </section>
    {data?.cloud_coverage && <CloudCoverage coverage={data.cloud_coverage} />}
    <div className="feature-grid">
      <section className="card feature-card">
        <h2>Monitoring Configuration</h2>
        {config && <form onSubmit={(event) => {
          event.preventDefault();
          void mutate(() => browserApi.agentConfigure(csrf, config));
        }}>
          <fieldset disabled={busy || data?.mode === "running" || data?.scheduled}>
            <legend>Index and timeframe</legend>
            <label><input type="checkbox" checked={config.sync_history} onChange={(event) =>
              setDraft({ ...config, sync_history: event.target.checked })} /> Sync prior-day history outside market hours</label>
            {(["nifty", "bank-nifty"] as const).map((index) => <label key={index}>
              <input type="checkbox" checked={config.indexes.includes(index)} onChange={(event) =>
                setDraft({ ...config, indexes: event.target.checked
                  ? [...config.indexes, index] : config.indexes.filter((value) => value !== index) })} />
              {index === "nifty" ? " NIFTY " : " BANK NIFTY "}
            </label>)}
            <select aria-label="Timeframe" value={config.interval} onChange={(event) =>
              setDraft({ ...config, interval: event.target.value as AgentConfig["interval"] })}>
              <option>5m</option><option>15m</option><option>1h</option>
            </select>
          </fieldset>
          <fieldset disabled={busy || data?.mode === "running"}>
            <legend>Research strategies</legend>
            {strategies.map((strategy) => <label key={strategy}>
              <input type="checkbox" checked={config.strategies.includes(strategy)} onChange={(event) =>
                setDraft({ ...config, strategies: event.target.checked
                  ? [...config.strategies, strategy] : config.strategies.filter((value) => value !== strategy) })} />
              {" " + strategy + " "}
            </label>)}
          </fieldset>
          <button className="btn" disabled={busy || !draft || !config.indexes.length || !config.strategies.length}>
            Save configuration
          </button>
          {draft && <button className="btn" type="button" onClick={() => setDraft(undefined)}>Discard changes</button>}
        </form>}
      </section>
      <section className="card feature-card">
        <h2>Execution Permission</h2>
        <p>{permission.error ?? (permission.data ? `Blocked · ${label(permission.data.reason)}` : "Loading…")}</p>
        {permission.data && <Details data={permission.data.checks} />}
      </section>
      <section className="card feature-card">
        <h2>Shadow Evaluation</h2>
        <p>Subsequent underlying-index movement.</p>
        {shadow.error && <p role="alert">{shadow.error}</p>}
        {shadow.data && <Details data={shadow.data} />}
      </section>
      <section className="card feature-card">
        <h2>System Health</h2>
        {health.error && <p role="alert">{health.error}</p>}
        {health.data && <Details data={health.data} />}
        <Link href="/ai-analyst">Open local AI Analyst</Link>
      </section>
      <TelegramNotifications />
      <History kind="signal" title="Signal Research Journal" />
      <History kind="job" title="Scheduled Jobs" />
      <History kind="notification" title={`Notifications (${unread.data?.count ?? "—"} unread)`} />
      <History kind="report" title="Daily Research Reports" />
      <History kind="activity" title="Activity History" />
    </div>
  </>;
}
