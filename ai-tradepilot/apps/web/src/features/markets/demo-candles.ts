import type { UTCTimestamp } from "lightweight-charts";

export const symbols = ["NIFTY 50", "BANK NIFTY"] as const;
export const timeframes = ["5m", "15m", "1h"] as const;

export type Symbol = (typeof symbols)[number];
export type Timeframe = (typeof timeframes)[number];

const minutes = { "5m": 5, "15m": 15, "1h": 60 };

export function demoCandles(symbol: Symbol, timeframe: Timeframe) {
  const bank = symbol === "BANK NIFTY";
  const interval = minutes[timeframe];
  const movement = (bank ? 29 : 13) * Math.sqrt(interval / 15);
  const phase = (bank ? 1.5 : 0) + interval / 23;
  const firstSession = Date.UTC(2025, 0, 6, 3, 45) / 1000; // 09:15 IST
  const barsPerSession = Math.floor(375 / interval);
  let price = bank ? 50750 : 23950;
  let ema = price;
  let turnover = 0;
  let cumulativeVolume = 0;

  return Array.from({ length: 45 }, (_, index) => {
    const bar = index % barsPerSession;
    const session = Math.floor(index / barsPerSession);
    const day = session + 2 * Math.floor(session / 5);
    const time = (firstSession + day * 86400 + bar * interval * 60) as UTCTimestamp;
    const open = price;
    const close = open + movement * (Math.sin(index * 1.71 + phase) + 0.7 * Math.cos(index * 0.83) + (index > 25 ? 0.2 : -0.08));
    const high = Math.max(open, close) + movement * (0.4 + (index % 4) * 0.2);
    const low = Math.min(open, close) - movement * (0.4 + (index % 3) * 0.23);
    const volume = 100 * (9 + (index * 13 + interval) % 22);
    price = close;
    ema += (close - ema) * (2 / 21);
    if (bar === 0) {
      turnover = 0;
      cumulativeVolume = 0;
    }
    turnover += ((high + low + close) / 3) * volume;
    cumulativeVolume += volume;
    return { time, open, high, low, close, volume, ema, vwap: turnover / cumulativeVolume };
  });
}
