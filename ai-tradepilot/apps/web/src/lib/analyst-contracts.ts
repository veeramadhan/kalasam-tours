import { z } from "zod";
import { windowSchema } from "./research-contracts";

const stamp = z.string().nullable();
const source = z.object({ label: z.string(), as_of: stamp });
export const analystSection = z.object({
  topic: z.string(), title: z.string(), markdown: z.string(), sources: z.array(source),
});
export const analystContext = windowSchema.pick({ index: true, interval: true }).extend({
  instrument: z.string(), session: z.string(), source: z.string(), checked_at: z.string(),
  quote_at: stamp, candle_at: stamp, freshness: z.string(),
  candle_completed_at: stamp.optional(), candle_expected_at: stamp.optional(),
  candle_freshness: z.string().optional(),
  facts: z.array(z.object({ id: z.string(), topic: z.string(), text: z.string(), source: z.string(), as_of: stamp })),
});
export const analystStatus = z.object({
  status: z.enum(["ready", "unavailable", "no_models"]), models: z.array(z.string()), default: z.string(),
});
export const analystConversation = z.object({ id: z.uuid(), title: z.string(), updated_at: z.string(), created_at: z.string() });
export const analystMessage = z.object({
  id: z.uuid(), role: z.enum(["user", "assistant"]), content: z.string(), created_at: z.string(),
  metadata: z.object({ status: z.string().optional(), model: z.string().optional(), reason: stamp.optional(),
    timing: z.record(z.string(), z.number()).optional(), sections: z.array(analystSection).optional() }),
});
export const analystCancel = z.object({ status: z.string(), cancel_requested: z.boolean() });
export const analystEvent = z.discriminatedUnion("type", [
  z.object({ type: z.literal("started"), generation_id: z.uuid() }),
  z.object({ type: z.literal("context"), context: analystContext }),
  z.object({ type: z.literal("progress"), phase: z.string() }),
  analystSection.extend({ type: z.literal("section") }),
  z.object({ type: z.literal("done"), status: z.string(), reason: stamp.optional(), model: z.string().optional(),
    report_id: z.uuid().optional(), timing: z.record(z.string(), z.number()).optional() }),
  z.object({ type: z.literal("error"), code: z.string(), message: z.string() }),
]);

export type AnalystContext = z.infer<typeof analystContext>;
export type AnalystSection = z.infer<typeof analystSection>;
export type AnalystEvent = z.infer<typeof analystEvent>;
export type AnalystScope = Pick<AnalystContext, "index" | "interval"> & {
  include_drafts: boolean; expiry?: string; model?: string;
};
