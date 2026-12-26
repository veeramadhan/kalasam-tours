"use client";

import {
  CandlestickSeries, ColorType, createChart, HistogramSeries,
  type CandlestickData, type IChartApi, type ISeriesApi,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

export type ChartBar = CandlestickData & { volume?: number };

const positive = "#42d3a1";
const negative = "#f17b86";

export function CandlestickChart({ bars, label }: { bars: ChartBar[]; label: string }) {
  const container = useRef<HTMLDivElement>(null);
  const series = useRef<{ chart: IChartApi; price: ISeriesApi<"Candlestick">; volume: ISeriesApi<"Histogram"> } | null>(null);
  const fitted = useRef(false);

  useEffect(() => {
    if (!container.current) return;
    const chart = createChart(container.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#91a3b6", attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: "#263748" } },
    });
    const price = chart.addSeries(CandlestickSeries, {
      upColor: positive, downColor: negative, wickUpColor: positive, wickDownColor: negative,
      borderVisible: false, priceLineVisible: false,
    });
    price.priceScale().applyOptions({ scaleMargins: { top: 0.05, bottom: 0.19 } });
    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "", priceLineVisible: false, lastValueVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0.02 } });
    series.current = { chart, price, volume };

    return () => {
      series.current = null;
      fitted.current = false;
      chart.remove();
    };
  }, []);

  useEffect(() => {
    const current = series.current;
    if (!current) return;
    current.price.setData(bars);
    current.volume.setData(bars.flatMap(({ time, volume, open, close }) => volume === undefined ? [] : [{
      time, value: volume, color: close >= open ? "#23594e" : "#603e4b",
    }]));
    if (!fitted.current) {
      current.chart.timeScale().fitContent();
      fitted.current = true;
    }
  }, [bars]);

  const last = bars.at(-1);
  return <div ref={container} className="chart-wrap" role="img"
    aria-label={`${label}. Last close ${last?.close.toFixed(2) ?? "unavailable"}.`} />;
}
