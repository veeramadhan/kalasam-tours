import { DemoButton } from "@/components/ui/feedback";
import { MarketChart } from "@/features/markets/MarketChart";

export function MarketIntelligence() {
  return (
    <>
      <p className="section-intro">Research terminal for index candles, price action, volatility and market regimes. All data below is illustrative until Upstox is connected.</p>
      <div className="feature-grid">
        <div className="wide">
          <MarketChart />
        </div>
        <section className="card feature-card">
          <h2>Market Regime</h2>
          <div className="list-lines">
            <div>
              NIFTY 50
              <span>Awaiting feed</span>
            </div>
            <div>
              BANK NIFTY
              <span>Awaiting feed</span>
            </div>
            <div>
              Volatility
              <span>Unknown</span>
            </div>
            <div>
              Market structure
              <span>Not analyzed</span>
            </div>
          </div>
        </section>
        <section className="card feature-card">
          <h2>Candlestick Intelligence</h2>
          <p>Research engulfing, doji, hammer, failed breakouts, VWAP reactions and liquidity sweeps. Patterns require statistical validation.</p>
          <DemoButton className="chip" message="Candle scanner requires historical or live market data.">Run pattern scan</DemoButton>
        </section>
        <section className="card feature-card wide">
          <h2>Data Source</h2>
          <p>Upstox read-only Analytics Token (not connected). The interface will display authenticated market data once a backend is configured.</p>
          <span className="tag">DEMO / NO LIVE FEED</span>
        </section>
      </div>
    </>
  );
}
