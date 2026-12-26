import { z } from "zod";

export const agentConfig = z.object({
  indexes: z.array(z.enum(["nifty", "bank-nifty"])),
  interval: z.enum(["5m", "15m", "1h"]),
  strategies: z.array(z.string()),
  horizons: z.array(z.number()),
  options_minutes: z.number(),
  premarket_minutes: z.number(),
  retention_days: z.number(),
  sync_history: z.boolean().default(false),
});
const dailyCloudCoverage = z.object({
  date: z.string(),
  calendar_verified: z.boolean(),
  research: z.object({
    expected: z.number(), session_total: z.number(), completed: z.number(),
    on_time: z.number(), late: z.number(), missed: z.number(), recovered: z.number(),
  }).optional(),
  telegram: z.object({
    expected: z.number(), session_total: z.number(), sent: z.number(), failed: z.number(),
    pending: z.number(), missing: z.number(), delayed: z.number(),
    max_delay_seconds: z.number().nullable(), coverage_percent: z.number().nullable(),
  }).optional(),
});

export const agentStatus = z.object({
  mode: z.string(), state: z.string(), config: agentConfig,
  scheduled: z.boolean().optional(), health: z.string().optional(),
  heartbeat: z.string().nullish(), session: z.string().nullish(),
  last_successful_cycle: z.string().nullish(),
  cloud_coverage: dailyCloudCoverage.optional(),
  next_task: z.string().nullish(), last_cycle: z.string().nullish(),
  last_candle: z.string().nullish(), freshness: z.string().nullish(),
  error: z.string().nullish(), rejection: z.string().nullish(),
  stream: z.string().nullish(), failures: z.number().optional(),
  candle_statuses: z.record(z.string(), z.object({
    start: z.string().nullable(), completed: z.string().nullable(), expected: z.string().nullable(),
    freshness: z.string(), error: z.string().nullable(),
  })).optional(),
  options: z.record(z.string(), z.unknown()).optional(),
});
export const agentHistory = z.array(z.object({
  id: z.string(), key: z.string(), read: z.boolean(), created_at: z.string(),
  payload: z.record(z.string(), z.unknown()),
}));
export const agentPermission = z.object({
  eligible: z.boolean(), reason: z.string(), checks: z.record(z.string(), z.string()),
});
export const agentDetails = z.record(z.string(), z.unknown());
export type AgentConfig = z.infer<typeof agentConfig>;
export type AgentFeed = "job" | "activity" | "signal" | "notification" | "report";

export const telegramStatus = z.object({
  enabled: z.boolean(), health: z.string(), last_delivery: z.string().nullable(),
  next_update: z.string().nullable(), sent: z.number(), failed: z.number(),
  history: z.array(z.object({
    id: z.uuid(), kind: z.string(), status: z.string(), attempts: z.number(),
    created_at: z.string(), delivered_at: z.string().nullable(), error: z.string().nullable(),
  })),
});

export type DailyCloudCoverage = z.infer<typeof dailyCloudCoverage>;
