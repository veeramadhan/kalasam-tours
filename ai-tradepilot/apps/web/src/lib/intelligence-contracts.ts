import { z } from "zod";

const metric = z.object({
  scored: z.number(), correct: z.number(), accuracy: z.number().nullable(),
});
const comparison = z.object({
  strategy: z.string(), scanner_version: z.string(), horizon: z.number(), active: metric, shadow: metric,
});
const counts = z.record(z.string(), z.number());

export const intelligenceOverview = z.object({
  report: z.object({
    day: z.string(), finalized: z.boolean(), signals: z.number(), candidates: z.number(),
    first_quotes: z.number(), quotes_with_depth: z.number(), quotes_with_verified_depth: z.number(), bars_5m: z.number(),
    decisions: counts, reasons: counts, outcomes: counts, strategy_versions: counts,
    paper: z.object({
      realized_pnl: z.string().nullable(), entries: z.number().nullable(),
      exit_unresolved: z.boolean().nullable(), closed_trades: z.number(), expectancy_pnl: z.string().nullable(),
    }),
    accuracy: z.array(metric.extend({
      dimension: z.string(), group: z.string(), horizon: z.number(),
    })),
    expectancy: z.array(z.object({
      horizon: z.number(), observations: z.number(), net_pct: z.number(),
    })),
    shadow: z.array(comparison),
  }).nullable(),
  available_days: z.array(z.string()),
  validation: z.object({
    status: z.string(), sessions: z.number(),
    splits: z.array(z.object({
      name: z.string(), sessions: z.number(), start: z.string(), end: z.string(),
      comparisons: z.array(comparison),
    })),
  }),
});
