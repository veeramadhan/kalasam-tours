import { equityPortfolio } from "./equity-contracts";
import { intelligenceOverview } from "./intelligence-contracts";
import { scannerConfiguration, scannerStatus, stockSignal, type ScannerConfiguration } from "./scanner-contracts";
import {
  agentConfig, agentDetails, agentHistory, agentPermission, agentStatus, telegramStatus,
  type AgentConfig, type AgentFeed,
} from "./agent-contracts";
import { z } from "zod";
import {
  instrumentsSchema, optionsSchema, overviewSchema, type MarketIndex, type MarketInterval,
} from "./market-contracts";

import {
  estimateSchema, eventSchema, killSchema, orderSchema, paperAccountSchema, performanceSchema,
  positionSchema, riskSchema, type Entry,
} from "./paper-contracts";

import {
  coverageSchema, jobSchema, parametersSchema, researchEquitySchema, researchResultSchema,
  researchTradeSchema, strategySchema, type BacktestRequest, type ResearchParameters, type ResearchWindow,
} from "./research-contracts";

import {
  mlComparison, mlCoverage, mlDataset, mlEvaluation, mlJob, mlJobDetail, mlModel, mlSignal, type MLScope,
} from "./ml-contracts";

import {
  analystCancel, analystContext, analystConversation, analystEvent, analystMessage, analystStatus,
  type AnalystEvent, type AnalystScope,
} from "./analyst-contracts";

const session = z.object({
  username: z.string(),
  expires_at: z.string(),
  csrf_token: z.string(),
});
const health = z.object({ status: z.literal("ready") });
const failure = z.object({ error: z.object({ code: z.string(), message: z.string() }) });

export type Session = z.infer<typeof session>;
export type { PaperAccount } from "./paper-contracts";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

export function createApi(base: string, cookie?: string, upstreamHeaders?: HeadersInit) {
  async function request<T>(
    path: string,
    schema: z.ZodType<T> | null,
    options: RequestInit = {},
  ): Promise<T> {
    const headers = new Headers(upstreamHeaders);
    new Headers(options.headers).forEach((value, name) => headers.set(name, value));
    if (cookie) headers.set("Cookie", cookie);
    let response: Response;
    try {
      response = await fetch(`${base}/api/v1${path}`, {
        ...options, headers, credentials: "same-origin", cache: "no-store", redirect: "error",
        signal: options.signal
          ? AbortSignal.any([options.signal, AbortSignal.timeout(18000)])
          : AbortSignal.timeout(8000),
      });
    } catch {
      throw new ApiError(503, "backend_unavailable", "The API is unavailable. Try again shortly.");
    }
    if (!response.ok) {
      const parsed = failure.safeParse(await response.json().catch(() => null));
      throw new ApiError(
        response.status,
        parsed.success ? parsed.data.error.code : "request_failed",
        parsed.success ? parsed.data.error.message : "The API could not complete the request.",
      );
    }
    if (schema === null) return undefined as T;
    const parsed = schema.safeParse(await response.json().catch(() => null));
    if (!parsed.success) {
      throw new ApiError(502, "invalid_response", "The API returned an unexpected response.");
    }
    return parsed.data;
  }

  function mutate<T>(path: string, schema: z.ZodType<T>, token: string, body: unknown, method = "POST") {
    return request(path, schema, {
      method, headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
      body: JSON.stringify(body),
    });
  }

  async function analystStream(
    path: string, token: string, body: object, signal: AbortSignal, consume: (event: AnalystEvent) => void,
  ) {
    const response = await fetch(`${base}/api/v1/analyst${path}`, {
      method: "POST", credentials: "same-origin", cache: "no-store", signal,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": token }, body: JSON.stringify(body),
    });
    if (!response.ok) {
      const outcome = failure.safeParse(await response.json().catch(() => null));
      throw new ApiError(response.status, outcome.success ? outcome.data.error.code : "request_failed",
        outcome.success ? outcome.data.error.message : "The analyst request failed.");
    }
    if (!response.body) throw new ApiError(502, "stream_missing", "The analyst stream is unavailable.");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let complete = false;
    function readLine(line: string) {
      if (!line.trim()) return;
      const event = analystEvent.parse(JSON.parse(line));
      consume(event);
      if (event.type === "done" || event.type === "error") complete = true;
    }
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) readLine(line);
        if (buffer.length > 32000) throw new Error("Analyst event exceeded the size limit.");
      }
      readLine(buffer);
      if (!complete) throw new ApiError(502, "stream_interrupted", "The analyst stream ended before completion.");
    } finally {
      await reader.cancel().catch(() => {});
    }
  }

  return {
    strategyIntelligence: (signal: AbortSignal, day?: string) => request(
      `/strategy-intelligence${day ? `?day=${encodeURIComponent(day)}` : ""}`,
      intelligenceOverview, { signal },
    ),
    scanner: (signal: AbortSignal) => request("/scanner", scannerStatus, { signal }),
    scannerSignals: (signal: AbortSignal, instrument?: string) => {
      const filter = instrument ? `?instrument=${encodeURIComponent(instrument)}` : "";
      return request(`/scanner/signals${filter}`, z.array(stockSignal), { signal });
    },
    scannerConfigure: (token: string, body: ScannerConfiguration) =>
      mutate("/scanner/configuration", scannerConfiguration, token, body, "PUT"),
    agentStatus: (signal: AbortSignal) => request("/agent/status", agentStatus, { signal }),
    telegramStatus: (signal: AbortSignal) => request("/agent/telegram", telegramStatus, { signal }),
    telegramTest: (token: string) =>
      mutate("/agent/telegram/test", z.object({ queued: z.boolean() }), token, {}),
    agentHistory: (kind: AgentFeed, signal: AbortSignal) =>
      request(`/agent/history/${kind}`, agentHistory, { signal }),
    agentShadow: (signal: AbortSignal) => request("/agent/shadow", agentDetails, { signal }),
    agentHealth: (signal: AbortSignal) => request("/agent/health", agentDetails, { signal }),
    agentPermission: (signal: AbortSignal) => request("/agent/permission", agentPermission, { signal }),
    agentUnread: (signal: AbortSignal) =>
      request("/agent/notifications/unread", z.object({ count: z.number() }), { signal }),
    agentControl: (token: string, action: "start" | "pause" | "stop") =>
      mutate(`/agent/control/${action}`, agentStatus, token, {}),
    agentConfigure: (token: string, body: AgentConfig) =>
      mutate("/agent/configuration", agentConfig, token, body, "PUT"),
    agentRead: (token: string, id: string) =>
      mutate(`/agent/notifications/${id}/read`, agentDetails, token, {}),
    agentCancel: (token: string, id: string) =>
      mutate(`/agent/jobs/${id}/cancel`, agentDetails, token, {}),
    analystHealth: (signal: AbortSignal) => request("/analyst/health", analystStatus, { signal }),
    analystConversations: (signal: AbortSignal) => request("/analyst/conversations", z.array(analystConversation), { signal }),
    createAnalystConversation: (token: string, title: string) =>
      mutate("/analyst/conversations", analystConversation, token, { title }),
    analystMessages: (id: string, signal: AbortSignal) =>
      request(`/analyst/conversations/${id}/messages`, z.array(analystMessage), { signal }),
    deleteAnalystConversation: (token: string, id: string) =>
      request(`/analyst/conversations/${id}`, null, { method: "DELETE", headers: { "X-CSRF-Token": token } }),
    analystContext: (scope: AnalystScope, signal: AbortSignal) => {
      const params = new URLSearchParams({ index: scope.index, interval: scope.interval,
        include_drafts: String(scope.include_drafts) });
      if (scope.expiry) params.set("expiry", scope.expiry);
      return request(`/analyst/context?${params}`, analystContext, { signal });
    },
    analystChat: (token: string, id: string, scope: AnalystScope, question: string, signal: AbortSignal,
      consume: (event: AnalystEvent) => void) =>
      analystStream(`/conversations/${id}/chat`, token, { ...scope, question }, signal, consume),
    analystReport: (token: string, scope: AnalystScope, signal: AbortSignal, consume: (event: AnalystEvent) => void) =>
      analystStream("/reports", token, scope, signal, consume),
    cancelAnalyst: (token: string, id: string) =>
      mutate(`/analyst/generations/${id}/cancel`, analystCancel, token, {}),
    mlCoverage: (params: ResearchWindow, signal: AbortSignal) =>
      request(`/ml/coverage?${new URLSearchParams(params)}`, mlCoverage, { signal }),
    mlDatasets: (signal: AbortSignal) => request("/ml/datasets", z.array(mlDataset), { signal }),
    mlPrepare: (token: string, params: ResearchWindow & { horizon: MLScope["horizon"]; threshold_bps: number; volatility_adjusted: boolean }) =>
      mutate("/ml/datasets", mlJob, token, params),
    mlTrain: (token: string, dataset_id: string, algorithm: string, trials: number) =>
      mutate("/ml/train", mlJob, token, { dataset_id, algorithm, trials }),
    mlJobs: (signal: AbortSignal) => request("/ml/jobs", z.array(mlJob), { signal }),
    mlJob: (id: string, signal: AbortSignal) => request(`/ml/jobs/${id}`, mlJobDetail, { signal }),
    mlCancel: (token: string, id: string) => mutate(`/ml/jobs/${id}/cancel`, mlJob, token, {}),
    mlModels: (signal: AbortSignal) => request("/ml/models", z.array(mlModel), { signal }),
    mlEvaluation: (id: string, signal: AbortSignal) => request(`/ml/models/${id}/evaluation`, mlEvaluation, { signal }),
    mlComparison: (id: string, signal: AbortSignal) =>
      request(`/ml/comparison?dataset_id=${encodeURIComponent(id)}`, z.array(mlComparison), { signal }),
    mlApproval: (token: string, id: string, action: "approve" | "deactivate", reason: string) =>
      mutate(`/ml/models/${id}/${action}`, mlModel, token, { reason }),
    mlSignal: (scope: MLScope, signal: AbortSignal) =>
      request(`/ml/signal?${new URLSearchParams({ ...scope, horizon: String(scope.horizon) })}`, mlSignal, { signal }),
    mlInfer: (token: string, scope: MLScope, threshold_bps: number) =>
      mutate("/ml/inference", mlSignal, token, { ...scope, threshold_bps }),
    mlPredictions: (signal: AbortSignal) => request("/ml/predictions", z.array(mlSignal), { signal }),
    researchStrategies: (signal: AbortSignal) => request("/research/strategies", z.array(strategySchema), { signal }),
    researchCoverage: (params: ResearchWindow, signal: AbortSignal) =>
      request(`/research/coverage?${new URLSearchParams(params)}`, coverageSchema, { signal }),
    researchJobs: (signal: AbortSignal) => request("/research/jobs", z.array(jobSchema), { signal }),
    syncHistory: (token: string, params: ResearchWindow) => mutate("/research/sync", jobSchema, token, params),
    saveResearchParameters: (token: string, id: string, parameters: ResearchParameters) =>
      mutate(`/research/strategies/${encodeURIComponent(id)}`, parametersSchema, token, parameters, "PUT"),
    createBacktest: (token: string, body: BacktestRequest) => mutate("/research/backtests", jobSchema, token, body),
    cancelResearch: (token: string, id: string) => mutate(`/research/jobs/${id}/cancel`, jobSchema, token, {}),
    researchResult: (id: string, signal: AbortSignal) =>
      request(`/research/backtests/${id}/results`, researchResultSchema, { signal }),
    researchTrades: (id: string, signal: AbortSignal) =>
      request(`/research/backtests/${id}/trades`, z.array(researchTradeSchema), { signal }),
    researchEquity: (id: string, signal: AbortSignal) =>
      request(`/research/backtests/${id}/equity`, z.array(researchEquitySchema), { signal }),
    paperOrders: (signal: AbortSignal) => request("/paper/orders", z.array(orderSchema), { signal }),
    paperPositions: (signal: AbortSignal) => request("/paper/positions", z.array(positionSchema), { signal }),
    paperRisk: (signal: AbortSignal) => request("/paper/risk", riskSchema, { signal }),
    paperEvents: (signal: AbortSignal) => request("/paper/risk/events", z.array(eventSchema), { signal }),
    paperJournal: (signal: AbortSignal) => request("/paper/journal", z.array(positionSchema), { signal }),
    paperPerformance: (signal: AbortSignal) => request("/paper/performance", performanceSchema, { signal }),
    previewPaper: (token: string, entry: Entry) => mutate("/paper/orders/preview", estimateSchema, token, entry),
    submitPaper: (token: string, entry: Entry, idempotency_key: string) =>
      mutate("/paper/orders", orderSchema, token, { ...entry, idempotency_key }),
    closePaper: (token: string, id: string, idempotency_key: string) =>
      mutate(`/paper/positions/${id}/close`, orderSchema, token, { idempotency_key }),
    updatePaperRisk: (token: string, settings: Record<string, string | number>) =>
      mutate("/paper/risk", riskSchema, token, settings, "PUT"),
    setPaperKill: (token: string, active: boolean, reason: string) =>
      mutate("/paper/kill-switch", killSchema, token, { active, reason }),
    savePaperNote: (token: string, id: string, notes: string) =>
      mutate(`/paper/journal/${id}`, positionSchema, token, { notes }, "PUT"),
    marketOverview: (index: MarketIndex, interval: MarketInterval, signal: AbortSignal) =>
      request(`/market/overview?${new URLSearchParams({ index, interval })}`, overviewSchema, { signal }),
    marketInstruments: (index: MarketIndex, signal: AbortSignal) =>
      request(`/market/instruments?${new URLSearchParams({ index })}`, instrumentsSchema, { signal }),
    marketOptions: (index: MarketIndex, expiry: string, signal: AbortSignal) =>
      request(`/market/options?${new URLSearchParams({ index, expiry })}`, optionsSchema, { signal }),
    session: () => request("/auth/session", session),
    equityPortfolio: (signal?: AbortSignal) => request("/equity-paper/portfolio", equityPortfolio, { signal }),
    summary: (signal?: AbortSignal) => request("/accounts/paper/summary", paperAccountSchema, { signal }),
    ready: () => request("/health/ready", health),
    login: (username: string, password: string) => request("/auth/login", session, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    }),
    logout: (csrfToken: string) => request<void>("/auth/logout", null, {
      method: "POST", headers: { "X-CSRF-Token": csrfToken },
    }),
  };
}

export const browserApi = createApi("");
