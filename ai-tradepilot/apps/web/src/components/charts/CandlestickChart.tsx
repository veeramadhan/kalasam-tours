"use client";

import { CandlestickSeries, ColorType, createChart, HistogramSeries, LineSeries, type CandlestickData } from "lightweight-charts";
import { useEffect, useRef } from "react";

type ChartBar = CandlestickData & { volume: number; ema: number; vwap: number };

const positive = "#42d3a1";
const negative = "#f17b86";

export function CandlestickChart({ bars, label }: { bars: ChartBar[]; label: string }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current) return;
    const chart = createChart(container.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#91a3b6", attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: "#263748" } },
      rightPriceScale: { visible: false },
      timeScale: { visible: false },
    });
    const price = chart.addSeries(CandlestickSeries, {
      upColor: positive, downColor: negative, wickUpColor: positive, wickDownColor: negative,
      borderVisible: false, lastValueVisible: false, priceLineVisible: false,
    });
    price.priceScale().applyOptions({ scaleMargins: { top: 0.05, bottom: 0.19 } });
    price.setData(bars);
    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "", priceLineVisible: false, lastValueVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0.02 } });
    volume.setData(bars.map(({ time, volume, open, close }) => ({
      time, value: volume, color: close >= open ? "#23594e" : "#603e4b",
    })));
    const overlays = [
      { key: "ema", color: "#e8c88a" },
      { key: "vwap", color: "#65c7ef" },
    ] as const;
    for (const { key, color } of overlays) {
      const line = chart.addSeries(LineSeries, {
        color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      });
      line.setData(bars.map((bar) => ({ time: bar.time, value: bar[key] })));
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars]);

  const last = bars.at(-1);
  return <div ref={container} className="chart-wrap" role="img"
    aria-label={`${label}. Last illustrative close ${last?.close.toFixed(2) ?? "unavailable"}.`} />;
}
