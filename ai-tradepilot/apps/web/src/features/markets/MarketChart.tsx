"use client";

import { useCallback, useState } from "react";
import type { UTCTimestamp } from "lightweight-charts";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { TableScroll } from "@/components/ui/TableScroll";
import { browserApi } from "@/lib/api-client";
import {
  indexes, marketIntervals, marketMessage, marketTimestamp, sessionLabels,
  type MarketIndex, type MarketInterval, type MarketOverview,
} from "@/lib/market-contracts";
import { useMarketQuery } from "./useMarketQuery";

const noCandles: MarketOverview["candles"] = [];

const streamLabels = {
  disabled: "Streaming disabled",
  idle: "Stream idle",
  connecting: "Stream connecting",
  connected: "Stream connected",
  disconnected: "Stream disconnected",
};

function useIndexMarket(index: MarketIndex, interval: MarketInterval) {
  const request = useCallback(
    (signal: AbortSignal) => browserApi.marketOverview(index, interval, signal), [index, interval],
  );
  return useMarketQuery(`${index}:${interval}`, request, 15000);
}

export function MarketChart() {
  const [index, setIndex] = useState<MarketIndex>("nifty");
  const [interval, setInterval] = useState<MarketInterval>("15m");
  const markets = {
    nifty: useIndexMarket("nifty", interval),
    "bank-nifty": useIndexMarket("bank-nifty", interval),
  };
  const result = markets[index];
  const data = result?.data;
  const name = indexes.find(({ id }) => id === index)?.label;
  const candles = data?.candles ?? noCandles;
  const bars = candles.map((item) => ({
    time: (Date.parse(item.observed_at) / 1000) as UTCTimestamp,
    open: Number(item.open), high: Number(item.high), low: Number(item.low), close: Number(item.close),
    volume: item.volume ?? undefined,
  }));
  const latestCandle = candles.at(-1);

  return (
    <div className="stack market-panel">
      <section className="card chart-card" aria-busy={!result}>
        <div className="section-head">
          <h2>Price Action Intelligence</h2>
          {data && <span className="tag">Upstox</span>}
        </div>
        <div className="chart-toolbar">
          <div className="chart-controls" role="group" aria-label="Index">
            {indexes.map(({ id, label }) => (
              <button key={id} type="button" aria-pressed={index === id}
                className={index === id ? "chip active" : "chip"} onClick={() => setIndex(id)}>
                {label}
              </button>
            ))}
          </div>
          <div className="chart-controls timeframes" role="group" aria-label="Timeframe">
            {marketIntervals.map((value) => (
              <button key={value} type="button" aria-pressed={interval === value}
                className={interval === value ? "chip active" : "chip"} onClick={() => setInterval(value)}>
                {value}
              </button>
            ))}
          </div>
        </div>
        {bars.length ? (
          <CandlestickChart key={`${index}:${interval}`} bars={bars} label={`${name} ${interval} historical candlestick chart`} />
        ) : (
          <div className="chart-wrap market-empty" role="status">
            {!result ? "Loading candles…" : result.error ?? marketMessage(data?.candle_error ?? "missing_data")}
          </div>
        )}
        {data && <div className="chart-footer" aria-live="polite">
          <span>{sessionLabels[data.session]}</span>
          <span>{streamLabels[data.stream]}</span>
          {latestCandle && <span>Latest start {marketTimestamp(latestCandle.observed_at)}</span>}
          {data.candle_completed_at && <span>Completed {marketTimestamp(data.candle_completed_at)}</span>}
          {data.candle_freshness && <span>{data.candle_freshness.replaceAll("_", " ")}</span>}
          {latestCandle && data.candle_error && <span>{marketMessage(data.candle_error)}</span>}
          {data.candle_freshness === "delayed" && data.candle_expected_at &&
            <span>Expected completion {marketTimestamp(data.candle_expected_at)}</span>}
        </div>}
      </section>
      <section className="card">
        <div className="section-head"><h2>Index Quotes</h2></div>
        <TableScroll label="Index quotes table">
          <table>
            <thead>
              <tr><th scope="col">Index</th><th scope="col">Price (INR)</th><th scope="col">Timestamp</th><th scope="col">Quote status</th></tr>
            </thead>
            <tbody>
              {indexes.map(({ id, label }) => {
                const entry = markets[id];
                const market = entry?.data;
                const quote = market?.quote_error || market?.quote_quality === "future_timestamp" ? null : market?.quote;
                const status = !entry ? "Loading quote…"
                  : entry.error ?? marketMessage(market?.quote_error ?? market?.quote_quality ?? "unavailable");
                return (
                  <tr key={id}>
                    <th scope="row">{label}</th>
                    <td>{quote ? Number(quote.price).toLocaleString("en-IN", {
                      minimumFractionDigits: 2, maximumFractionDigits: 2,
                    }) : "—"}</td>
                    <td>{quote?.observed_at ? marketTimestamp(quote.observed_at)
                      : quote ? `Received ${marketTimestamp(quote.received_at)}` : "—"}</td>
                    <td aria-live="polite">{status}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      </section>
    </div>
  );
}
