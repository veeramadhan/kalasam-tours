import { z } from "zod";

export const universes = ["nifty50", "nifty100", "nifty200", "nifty500", "nse", "watchlist"] as const;
export const classifications = ["bullish", "bearish", "neutral", "insufficient_data"] as const;
export const scannerConfiguration = z.object({
  universe: z.enum(universes), watchlist: z.array(z.string()), threshold: z.number(),
  alert_threshold: z.number(), min_turnover: z.number(), max_spread_bps: z.number(),
});
export const stockSignal = z.object({
  symbol: z.string(), instrument_key: z.string(), timestamp: z.string(), expiry: z.string(),
  direction: z.string(), strategy: z.string(), score: z.number(), entry_zone: z.array(z.number()),
  stop_loss: z.number(), target: z.number(), risk_reward: z.number(), invalidation: z.string(),
});
const stock = z.object({
  key: z.string(), symbol: z.string(), name: z.string(), sector: z.string().nullable(),
  classification: z.enum(classifications), status: z.string(), reason: z.string().nullable(),
  score: z.number(), evidence: z.record(z.string(), z.unknown()).optional(),
  components: z.record(z.string(), z.number()).optional(), signal: stockSignal.nullable(),
});
export const scannerStatus = z.object({
  configuration: scannerConfiguration,
  latest: z.object({
    cutoff: z.string(), universe: z.enum(universes), scanned: z.number(), total: z.number(),
    failed: z.number(), stale: z.number(), stocks: z.array(stock), threshold: z.number(),
    sectors: z.record(z.string(), z.number()), unresolved: z.array(z.string()),
    quote_error: z.string().nullable(), quotes_verified: z.number(), benchmark_error: z.string().nullable(),
  }).nullable(),
  worker: z.object({ status: z.string(), heartbeat: z.string() }).nullable(),
  last_success: z.string().nullable(),
  watchlist: z.array(z.string()),
  heartbeat_overdue: z.boolean(),
});
export type ScannerConfiguration = z.infer<typeof scannerConfiguration>;
export type Stock = z.infer<typeof stock>;
