import { z } from "zod";

export const indexes = [
  { id: "nifty", label: "NIFTY 50" },
  { id: "bank-nifty", label: "BANK NIFTY" },
] as const;

export const marketIntervals = ["5m", "15m", "1h"] as const;

export type MarketIndex = (typeof indexes)[number]["id"];
export type MarketInterval = (typeof marketIntervals)[number];

const source = z.enum(["offline", "upstox"]);
const session = z.enum(["demo", "open", "closed", "unknown"]);
const decimal = z.string().regex(/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i)
  .refine((value) => Number.isFinite(Number(value)));
const timestamp = z.iso.datetime({ offset: true });

export const overviewSchema = z.object({
  source,
  session,
  stream: z.enum(["disabled", "idle", "connecting", "connected", "disconnected"]),
  quote: z.object({
    instrument_key: z.string(),
    price: decimal,
    observed_at: timestamp.nullable(),
    received_at: timestamp,
  }).nullable(),
  quote_quality: z.string(),
  quote_error: z.string().nullable(),
  candles: z.array(z.object({
    observed_at: timestamp,
    open: decimal,
    high: decimal,
    low: decimal,
    close: decimal,
    volume: z.number().nullable(),
  })),
  candle_freshness: z.string().optional(),
  candle_completed_at: z.string().nullable().optional(),
  candle_expected_at: z.string().nullable().optional(),
  candle_error: z.string().nullable(),
});

export type MarketOverview = z.infer<typeof overviewSchema>;

export const instrumentsSchema = z.object({
  source,
  expiries: z.array(z.iso.date()),
  error: z.string().nullable(),
});

const leg = z.object({
  instrument_key: z.string(),
  last_price: decimal.nullable(),
  bid: decimal.nullable(),
  ask: decimal.nullable(),
  open_interest: decimal.nullable(),
  iv: decimal.nullable(),
  delta: decimal.nullable(),
  gamma: decimal.nullable(),
  theta: decimal.nullable(),
  vega: decimal.nullable(),
  lot_size: z.number().nullable(),
}).nullable();

export type OptionLeg = NonNullable<z.infer<typeof leg>>;

export const optionsSchema = z.object({
  source,
  session,
  rows: z.array(z.object({ strike: decimal, call: leg, put: leg })),
  received_at: timestamp.nullable(),
  quality: z.string(),
  error: z.string().nullable(),
});

const messages: Record<string, string> = {
  offline_source: "Upstox market data is unavailable because the backend is in offline mode.",
  token_missing: "Upstox token is unavailable.",
  authentication_failed: "Upstox rejected the Analytics Token. It may be expired or revoked.",
  permission_denied: "Upstox denied this Analytics Token access.",
  disconnected: "The Upstox connection is unavailable.",
  rate_limited: "Upstox rate limit reached. Try again shortly.",
  missing_data: "The provider returned no observations.",
  malformed_response: "The provider response could not be validated.",
  expiry_unavailable: "This expiry is unavailable in the current instrument master.",
  instrument_mismatch: "The returned contracts did not match the instrument master.",
  stale: "Stale quote",
  missing_timestamp: "Source timestamp unavailable",
  future_timestamp: "Invalid source timestamp",
  fresh: "Fresh quote",
  demo: "Offline demo data",
};

export function marketMessage(code: string) {
  return messages[code] ?? "Market data is unavailable.";
}

export const sessionLabels: Record<z.infer<typeof session>, string> = {
  demo: "Offline demo",
  open: "Market open",
  closed: "Market closed",
  unknown: "Session status unavailable",
};

const marketDateTime = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "medium", timeZone: "Asia/Kolkata",
});

export function marketTimestamp(value: string) {
  return `${marketDateTime.format(new Date(value))} IST`;
}
