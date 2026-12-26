import { z } from "zod";

const position = z.object({
  symbol: z.string(), qty: z.number(), entry: z.string(), entry_at: z.string(),
  stop: z.string(), target: z.string(), mark: z.string(), mark_at: z.string(), entry_reason: z.string(),
});
const trade = position.extend({
  exit: z.string(), exit_at: z.string(), exit_reason: z.string(), pnl: z.string(),
});
const metrics = z.object({
  count: z.number(), pnl: z.string(), charges: z.string(), win_rate: z.number().nullable(),
  profit_factor: z.number().nullable(), max_drawdown: z.string(),
});
export const equityPortfolio = z.object({
  balance: z.string(), cash: z.string(), invested: z.string(), realized: z.string(),
  unrealized: z.string(), remaining_risk: z.string(), killed: z.boolean(), mark_verified: z.boolean(),
  position: position.nullable(), unresolved: position.nullish(), worker_recent: z.boolean(),
  heartbeat: z.string().nullish(), status: z.string().nullish(), performance: metrics,
  trades: z.array(trade),
  equity_curve: z.array(z.object({ at: z.string(), equity: z.string(), drawdown: z.string() })),
  daily_returns: z.array(z.object({ date: z.string(), pnl: z.string(), return_pct: z.number().nullable() })),
  breakdown: z.array(metrics.extend({ dimension: z.string(), bucket: z.string() })),
});
