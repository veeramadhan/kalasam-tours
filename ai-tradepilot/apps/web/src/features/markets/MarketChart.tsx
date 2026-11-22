"use client";

import { useMemo, useState } from "react";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { demoCandles, symbols, timeframes, type Symbol, type Timeframe } from "./demo-candles";

export function MarketChart() {
  const [symbol, setSymbol] = useState<Symbol>("NIFTY 50");
  const [timeframe, setTimeframe] = useState<Timeframe>("15m");
  const bars = useMemo(() => demoCandles(symbol, timeframe), [symbol, timeframe]);

  return (
    <section className="card chart-card">
      <div className="section-head">
        <h2>Price Action Intelligence</h2>
        <span className="tag">Illustrative candles</span>
      </div>
      <div className="chart-toolbar">
        <div className="chart-controls" role="group" aria-label="Index">
          {symbols.map((value) => (
            <button key={value} type="button" aria-pressed={symbol === value}
              className={symbol === value ? "chip active" : "chip"} onClick={() => setSymbol(value)}>
              {value}
            </button>
          ))}
        </div>
        <div className="chart-controls timeframes" role="group" aria-label="Timeframe">
          {timeframes.map((value) => (
            <button key={value} type="button" aria-pressed={timeframe === value}
              className={timeframe === value ? "chip active" : "chip"} onClick={() => setTimeframe(value)}>
              {value}
            </button>
          ))}
        </div>
      </div>
      <CandlestickChart bars={bars} label={`${symbol} ${timeframe} demo candlestick chart`} />
      <div className="chart-footer">
        <span>EMA 20 <b className="gold">●</b></span>
        <span>VWAP <b className="cyan">●</b></span>
        <span>Volume <b>●</b></span>
        <span className="chart-source">Synthetic prices and volume</span>
      </div>
    </section>
  );
}
