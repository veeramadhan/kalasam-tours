import { z } from "zod";

export const windowSchema = z.object({
  index: z.enum(["nifty", "bank-nifty"]), interval: z.enum(["5m", "15m", "1h"]),
  start: z.iso.date(), end: z.iso.date(),
});
const amount = z.union([z.string(), z.number()]);
export const parametersSchema = z.object({
  stop_atr: z.string(), target_r: z.string().nullable(), opening_bars: z.number(), rsi_threshold: z.number(),
});
export const strategySchema = z.object({
  slug: z.string(), name: z.string(), entry: z.string(), exit: z.string(), requires: z.string(),
  parameters: parametersSchema, version: z.number(), index_supported: z.boolean(),
});
export const jobSchema = z.object({
  id: z.uuid(), kind: z.enum(["sync", "backtest"]), status: z.enum(["queued", "running", "completed", "failed", "cancelled"]),
  progress: z.number(), error: z.string().nullable(), cancel_requested: z.boolean(),
  config: windowSchema.passthrough(),
});
export const coverageSchema = z.object({
  window: windowSchema,
  complete_days: z.number(), stored_bars: z.number(), options_available: z.boolean(),
  days: z.array(z.object({
    day: z.iso.date(), status: z.string(), missing: z.number().optional(), duplicates: z.number().optional(),
    invalid: z.number().optional(), conflicts: z.number().optional(),
  })),
});
const metrics = z.object({
  initial_capital: amount, final_capital: amount, gross_pnl: amount, net_pnl: amount, return: amount,
  total_trades: z.number(), wins: z.number(), losses: z.number(), win_rate: amount.nullable(),
  average_win: amount.nullable(), average_loss: amount.nullable(), profit_factor: amount.nullable(),
  expectancy: amount.nullable(), max_drawdown: amount, sharpe: amount.nullable(), sortino: amount.nullable(),
  charges: amount, consecutive_losses: z.number(), risk_rejections: z.record(z.string(), z.number()),
  regimes: z.record(z.string(), z.object({ trades: z.number(), net: amount })),
});
const segment = z.object({ label: z.string(), start: z.iso.date(), end: z.iso.date(), metrics });
export const researchResultSchema = z.object({
  metrics, data_fingerprint: z.string(), engine_version: z.number(), warnings: z.array(z.string()),
  excluded_sessions: z.array(z.object({ day: z.iso.date(), code: z.string() })),
  daily: z.array(z.object({ day: z.iso.date(), return: amount.nullable() })),
  monthly: z.array(z.object({ month: z.string(), return: amount.nullable(), opening: amount, ending: amount })),
  segments: z.array(segment), walk_forward: z.array(segment.extend({ train_start: z.iso.date(), train_end: z.iso.date() })),
  sensitivity: z.array(z.object({ parameter: z.string(), value: amount, metrics })),
  comparison: z.array(segment),
});
export const researchEquitySchema = z.object({ day: z.iso.date(), equity: amount, drawdown: amount });
export const researchTradeSchema = z.object({
  sequence: z.number(), day: z.iso.date(), entry_at: z.string(), exit_bar_at: z.string(),
  entry_price: amount, exit_price: amount, units: amount, gross: amount, charges: amount, net: amount,
  reason: z.string(), regime: z.string(),
});
export type ResearchWindow = z.infer<typeof windowSchema>;
export type ResearchJob = z.infer<typeof jobSchema>;
export type ResearchResult = z.infer<typeof researchResultSchema>;
export type ResearchEquity = z.infer<typeof researchEquitySchema>;
export type ResearchTrade = z.infer<typeof researchTradeSchema>;
export type ResearchParameters = z.infer<typeof parametersSchema>;
export type BacktestRequest = ResearchWindow & {
  mode: "index" | "options"; strategy: string; parameters: ResearchParameters;
  capital: string; trade_risk: string; daily_loss: string; max_entries: number;
  brokerage: string; charges_bps: number; slippage_bps: number;
};
