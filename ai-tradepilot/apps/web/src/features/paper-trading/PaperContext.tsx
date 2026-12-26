"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api-client";

const PaperContext = createContext({ csrf: "", revision: 0, refresh: () => {} });

export function PaperProvider({ csrf, children }: { csrf: string; children: ReactNode }) {
  const [revision, setRevision] = useState(0);
  return <PaperContext.Provider value={{ csrf, revision, refresh: () => setRevision((n) => n + 1) }}>
    {children}
  </PaperContext.Provider>;
}

export function usePaper() {
  return useContext(PaperContext);
}

export function paperError(error: unknown) {
  return error instanceof ApiError ? error.message : "The paper API request could not be completed.";
}

export function usePaperQuery<T>(read: (signal: AbortSignal) => Promise<T>, interval = 5000) {
  const { revision } = usePaper();
  const [result, setResult] = useState<{ data?: T; error?: string }>({});
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await read(controller.signal);
        if (!controller.signal.aborted) setResult({ data });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) window.location.replace("/login");
        else setResult({ error: paperError(error) });
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(load, interval);
      }
    }
    void load();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [read, revision, interval]);
  return result;
}
