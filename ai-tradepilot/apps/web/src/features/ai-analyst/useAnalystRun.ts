"use client";

import { useEffect, useRef, useState } from "react";
import { paperError, usePaper } from "@/features/paper-trading/PaperContext";
import { ApiError, browserApi } from "@/lib/api-client";
import type { AnalystContext, AnalystEvent, AnalystScope, AnalystSection } from "@/lib/analyst-contracts";

type Run = {
  busy: boolean;
  generationMs?: number;
  phase?: string;
  stopping?: boolean;
  context?: AnalystContext;
  sections: AnalystSection[];
  status?: string;
  model?: string;
  reason?: string | null;
  error?: string;
};
type Stream = (token: string, signal: AbortSignal, consume: (event: AnalystEvent) => void) => Promise<void>;

export function useAnalystRun() {
  const { csrf, refresh } = usePaper();
  const [run, setRun] = useState<Run>({ busy: false, sections: [] });
  const controller = useRef<AbortController | undefined>(undefined);
  const id = useRef<string | undefined>(undefined);
  const stopRequested = useRef(false);

  useEffect(() => () => controller.current?.abort(), []);

  async function start(stream: Stream) {
    if (controller.current) return;
    const abort = new AbortController();
    controller.current = abort;
    id.current = undefined;
    stopRequested.current = false;
    setRun({ busy: true, sections: [] });
    try {
      await stream(csrf, abort.signal, (event) => {
        if (event.type === "started") {
          id.current = event.generation_id;
          if (stopRequested.current) void browserApi.cancelAnalyst(csrf, event.generation_id).catch(() => abort.abort());
        }
        if (event.type === "context") setRun((value) => ({ ...value, context: event.context }));
        if (event.type === "progress") setRun((value) => ({ ...value, phase: event.phase }));
        if (event.type === "section") setRun((value) => ({ ...value, sections: [...value.sections, event] }));
        if (event.type === "done") setRun((value) => ({
          ...value, status: event.status, model: event.model, reason: event.reason,
          generationMs: event.timing?.generation_ms,
        }));
        if (event.type === "error") setRun((value) => ({ ...value, error: event.message }));
      });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) window.location.replace("/login");
      else if (abort.signal.aborted && stopRequested.current) setRun((value) => ({ ...value, status: "cancelled" }));
      else if (!abort.signal.aborted) setRun((value) => ({ ...value, error: paperError(error) }));
    } finally {
      controller.current = undefined;
      if (!abort.signal.aborted || stopRequested.current) {
        setRun((value) => ({ ...value, busy: false }));
        refresh();
      }
    }
  }

  async function stop() {
    if (!controller.current) return;
    stopRequested.current = true;
    setRun((value) => ({ ...value, stopping: true }));
    if (id.current) {
      try { await browserApi.cancelAnalyst(csrf, id.current); }
      catch { controller.current?.abort(); }
    }
  }

  return {
    run, stop,
    report: (scope: AnalystScope) => start((token, signal, consume) => browserApi.analystReport(token, scope, signal, consume)),
    chat: (thread: string, scope: AnalystScope, question: string) =>
      start((token, signal, consume) => browserApi.analystChat(token, thread, scope, question, signal, consume)),
  };
}
