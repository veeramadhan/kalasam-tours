import { z } from "zod";

const money = z.string().regex(/^-?\d+(?:\.\d+)?$/);
const dateTime = z.iso.datetime({ offset: true });
const killFields = {
  killed: z.boolean(), kill_reason: z.string().nullable(), kill_at: dateTime.nullable(),
};
export const paperAccountSchema = z.object({
  currency: z.literal("INR"), mode: z.literal("paper"), initial_capital: money, cash_balance: money,
  available_cash: money, reserved_buying_power: money, position_market_value: money,
  equity: money, realized_pnl: money, unrealized_pnl: money, daily_pnl: money, charges: money,
  remaining_daily_risk: money, open_positions: z.number(), mark_at: dateTime.nullable(),
  entry_block: z.string().nullable(), killed: z.boolean(), execution_depth_supported: z.boolean(),
});
export const killSchema = z.object(killFields);
export const riskSchema = z.object({
  ...killFields, spread_bps: z.number(), freshness_seconds: z.number(), slippage_ticks: z.number(),
  brokerage: money, statutory_bps: z.number(), transaction_bps: z.number(), max_trade_risk: money,
  daily_loss_threshold: money, max_daily_entries: z.number(), max_open_positions: z.number(),
  automatic_entries: z.literal(false),
});
export const estimateSchema = z.object({
  lot_size: z.number(), quantity: z.number(), price: money, charges: money,
  estimated_cost: money, planned_risk: money, quote_at: dateTime,
});
export const orderSchema = z.object({
  id: z.string(), created_at: dateTime, position_id: z.string().nullable(), instrument_key: z.string(),
  side: z.enum(["BUY", "SELL"]), status: z.string(), quantity: z.number().nullable(),
  rejection: z.string().nullable(), fill: z.object({
    price: money, quantity: z.number(), charges: money, quote_at: dateTime, executed_at: dateTime,
  }).nullable(),
});
export const positionSchema = z.object({
  id: z.string(), instrument_key: z.string(), symbol: z.string(), quantity: z.number(), entry_price: money,
  entry_fee: money, mark: money, marked_at: dateTime, stop: money, target: money.nullable(),
  opened_at: dateTime, exit_due_at: dateTime, exit_required: z.string().nullable(), closed_at: dateTime.nullable(),
  exit_price: money.nullable(), exit_fee: money.nullable(), net_pnl: money.nullable(),
  exit_reason: z.string().nullable(), notes: z.string(), unrealized_pnl: money.nullable(),
});
export const eventSchema = z.object({
  id: z.string(), created_at: dateTime, category: z.string(), code: z.string(), detail: z.string(),
  position_id: z.string().nullable(),
});
export const performanceSchema = z.object({
  realized_pnl: money, unrealized_pnl: money, charges: money, closed_count: z.number(),
  win_rate: money.nullable(), average_win: money.nullable(), average_loss: money.nullable(),
  max_drawdown: money.nullable(), equity_history: z.array(z.object({
    day: z.iso.date(), opening_equity: money, closing_equity: money, drawdown: money, entries: z.number(),
  })),
});

export type PaperAccount = z.infer<typeof paperAccountSchema>;
export type Estimate = z.infer<typeof estimateSchema>;
export type Position = z.infer<typeof positionSchema>;
export type Risk = z.infer<typeof riskSchema>;
export type Entry = { instrument_key: string; quantity: number; stop: string; target: string | null };
