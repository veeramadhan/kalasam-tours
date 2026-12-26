import { z } from "zod";
import { windowSchema } from "./research-contracts";

const classes = z.enum(["bearish", "neutral", "bullish"]);
const probabilities = z.object({ bearish: z.number(), neutral: z.number(), bullish: z.number() });
const scope = windowSchema.pick({ index: true, interval: true }).extend({ horizon: z.union([z.literal(1), z.literal(3), z.literal(5)]) });
const jobStatus = z.enum(["queued", "running", "completed", "failed", "cancelled"]);
export const mlJob = z.object({
  id: z.uuid(), kind: z.enum(["ml-dataset", "ml-train"]), status: jobStatus, progress: z.number(),
  cancel_requested: z.boolean(), error: z.string().nullable(),
});
export const mlJobDetail = z.object({ job: mlJob, logs: z.array(z.object({ message: z.string() })) });
export const mlCoverage = z.object({
  window: windowSchema, complete_sessions: z.number(), unsynced_days: z.number(),
  incomplete_days: z.number(), missing_candles: z.number(), duplicate_candles: z.number(),
});
export const mlDataset = z.object({
  id: z.uuid(), job_id: z.uuid(), created_at: z.string(), fingerprint: z.string(), feature_schema: z.number(),
  config: scope.extend({ start: z.iso.date(), end: z.iso.date(), threshold_bps: z.number(), volatility_adjusted: z.boolean() }),
  coverage: z.object({
    complete_sessions: z.number(), candles: z.number(), eligible: z.number(), features_ready: z.number(),
    first_session: z.iso.date(), last_session: z.iso.date(), feature_names: z.array(z.string()),
  }),
});
export const mlModel = scope.extend({
  id: z.uuid(), dataset_id: z.uuid(), created_at: z.string(), algorithm: z.string(), checksum: z.string(),
  status: z.enum(["draft", "approved", "inactive"]), feature_schema: z.number(),
});
const metrics = z.object({
  samples: z.number(), accuracy: z.number(), balanced_accuracy: z.number(), macro_f1: z.number(),
  log_loss: z.number(), brier: z.number(), coverage_at_50: z.number(),
  accuracy_at_50: z.number().nullable(), confusion: z.array(z.array(z.number())),
  calibration: z.array(z.object({ confidence: z.number(), accuracy: z.number(), count: z.number() })),
  classes: z.record(z.string(), z.object({ support: z.number(), precision: z.number().nullable(), recall: z.number().nullable() })),
});
const period = z.object({ start: z.iso.date(), end: z.iso.date(), samples: z.number(), sessions: z.number() });
const researchModel = z.object({ net_pnl: z.union([z.string(), z.number()]), total_trades: z.number() });
export const mlEvaluation = z.object({
  metrics, periods: z.record(z.string(), period), regimes: z.record(z.string(), metrics),
  uncertainty: z.object({ accuracy_95: z.array(z.number()), session_count: z.number() }).nullable(),
  feature_importance: z.array(z.object({ feature: z.string(), importance: z.number() })),
  modeled_research: z.object({ label: z.string(), unfiltered: researchModel, filtered: researchModel }).nullable(),
  walk_forward: z.array(z.object({ train: period, validation: period, uncalibrated: metrics })),
  held_out_predictions: z.array(z.object({
    candle_at: z.string(), target_at: z.string(), actual: classes, predicted: classes, probabilities,
  })),
});
export const mlComparison = z.object({ model: mlModel, metrics, held_out: period });
export const mlSignal = scope.extend({
  status: z.enum(["available", "abstain", "unavailable"]), code: z.string().nullable(),
  model_id: z.uuid().nullable(), algorithm: z.string().nullable(), candle_at: z.string().nullable(),
  completed_at: z.string().nullable(), predicted_at: z.string(), age_seconds: z.number().nullable(),
  feature_count: z.number(), required_features: z.number(), regime: z.string().nullable(),
  probabilities: probabilities.nullable(), predicted: classes.nullable(), limitations: z.array(z.string()),
});
export type MLScope = z.infer<typeof scope>;
export type MLSignal = z.infer<typeof mlSignal>;
export type MLModel = z.infer<typeof mlModel>;
export type MLJob = z.infer<typeof mlJob>;
export type MLEvaluation = z.infer<typeof mlEvaluation>;
