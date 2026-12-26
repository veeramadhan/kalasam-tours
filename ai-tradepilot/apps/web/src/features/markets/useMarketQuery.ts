"use client";

import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api-client";
import { marketMessage } from "@/lib/market-contracts";

type Result<T> = { key: string; data?: T; error?: string };

export function useMarketQuery<T extends { source: "upstox" | "offline" }>(
  key: string,
  request: (signal: AbortSignal) => Promise<T>,
  poll?: number,
) {
  const [result, setResult] = useState<Result<T>>();

  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load(initial = false) {
      try {
        if (initial || !poll || !document.hidden) {
          const data = await request(controller.signal);
          if (!controller.signal.aborted) {
            setResult(data.source === "upstox" ? { key, data } : { key, error: marketMessage("offline_source") });
          }
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) {
          window.location.replace("/login");
          return;
        }
        setResult({
          key,
          error: error instanceof ApiError ? error.message : "Market data is unavailable.",
        });
      } finally {
        if (poll && !controller.signal.aborted) timer = setTimeout(() => void load(), poll);
      }
    }

    void load(true);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [key, request, poll]);

  return result?.key === key ? result : undefined;
}
