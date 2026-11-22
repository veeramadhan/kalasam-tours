import { DemoButton } from "@/components/ui/feedback";

export function StrategyLab() {
  return (
    <>
      <p className="section-intro">Test and compare quantitative strategies on properly licensed historical data. Results remain empty until a backtesting engine is connected.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Strategy Configuration</h2>
          <div className="field">
            <label htmlFor="strategy-select">Research strategy</label>
            <select id="strategy-select">
              <option>EMA + VWAP Pullback</option>
              <option>Trend Continuation</option>
              <option>Breakout Confirmation</option>
              <option>Failed Breakout Reversal</option>
              <option>Mean Reversion</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="research-timeframe">Research timeframe</label>
            <select id="research-timeframe">
              <option>5 minutes</option>
              <option>15 minutes</option>
              <option>1 hour</option>
            </select>
          </div>
          <DemoButton className="action" message="Backtesting requires the Python engine and licensed historical candles.">Run backtest</DemoButton>
        </section>
        <section className="card feature-card">
          <h2>Backtest Results</h2>
          <div className="list-lines">
            <div>
              Net return
              <span>Not calculated</span>
            </div>
            <div>
              Maximum drawdown
              <span>Not calculated</span>
            </div>
            <div>
              Profit factor
              <span>Not calculated</span>
            </div>
            <div>
              Trades tested
              <span>0</span>
            </div>
          </div>
        </section>
      </div>
    </>
  );
}
