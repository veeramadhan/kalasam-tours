"use client";

import { formatPaperMoney, type PaperAccount } from "@/lib/paper-account";
import { browserApi } from "@/lib/api-client";
import { EquityPortfolio } from "./EquityPortfolio";
import { MarketChart } from "@/features/markets/MarketChart";
import { DashboardAnalyst } from "@/features/ai-analyst/DashboardAnalyst";
import { ResearchSignal } from "@/features/signals/ResearchSignal";
import { KillControl } from "@/features/paper-trading/KillControl";
import { AgentOverview } from "@/features/agent/AgentCenter";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";

export function Dashboard({ account }: { account: PaperAccount | null }) {
  const query = usePaperQuery(browserApi.summary);
  const data = query.data ?? (query.error ? null : account);
  const metrics = [
    ["Paper account equity", formatPaperMoney(data?.equity)],
    ["Available cash", formatPaperMoney(data?.available_cash)],
    ["Daily P&L", formatPaperMoney(data?.daily_pnl)],
    ["Open positions", String(data?.open_positions ?? "—")],
    ["Remaining daily risk", formatPaperMoney(data?.remaining_daily_risk)],
  ];
  return <>
    <EquityPortfolio />
    <h2>Options paper account</h2>
    <section className="grid-metrics" aria-label="Options paper account">
      {metrics.map(([name, value]) => <div className="card metric" key={name}>
        <div className="metric-label">{name}</div><div className="metric-val">{value}</div>
      </div>)}
    </section>
    {query.error && <p role="status">{query.error}</p>}
    <MarketChart />
    <div className="feature-grid">
      <KillControl />
      <AgentOverview />
      <DashboardAnalyst />
      <ResearchSignal index="nifty" interval="15m" horizon={3} />
      <section className="card feature-card">
        <h2>Options Paper Entry Status</h2>
        <p>{data ? data.entry_block?.replaceAll("_", " ") ?? (data.execution_depth_supported
          ? "Manual entries require a current executable quote." : "Entries unavailable · verified Upstox depth required.")
          : "Account status unavailable."}</p>
      </section>
    </div>
  </>;
}
