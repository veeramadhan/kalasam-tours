import { TableScroll } from "@/components/ui/TableScroll";
import { DemoButton } from "@/components/ui/feedback";
import { MarketChart } from "@/features/markets/MarketChart";

export function Dashboard() {
  return (
    <>
      <section className="grid-metrics">
        <div className="card metric">
          <div className="metric-label">Virtual Account Equity</div>
          <div className="metric-val">₹10,000.00</div>
          <div className="metric-note">Starting balance · demo account</div>
        </div>
        <div className="card metric">
          <div className="metric-label">Today&apos;s P&amp;L</div>
          <div className="metric-val positive">₹0.00</div>
          <div className="metric-note">No paper trades executed</div>
        </div>
        <div className="card metric">
          <div className="metric-label">Open Positions</div>
          <div className="metric-val">
            00
            <span style={{"fontSize": "12px", "color": "var(--muted)"}}>/ 01</span>
          </div>
          <div className="metric-note">Risk-controlled allocation</div>
        </div>
        <div className="card metric">
          <div className="metric-label">Daily Risk Budget</div>
          <div className="metric-val" style={{"color": "var(--gold)"}}>₹200</div>
          <div className="metric-note">₹100 max planned risk / trade</div>
        </div>
      </section>
      <div className="layout">
        <div className="stack">
          <MarketChart />
          <section className="card">
            <div className="section-head">
              <h2>Market Regime Monitor</h2>
              <span className="tag">Research preview</span>
            </div>
            <div className="mini-rows">
              <div className="mini-row">
                <span>Trend classification</span>
                <strong>Awaiting data</strong>
              </div>
              <div className="mini-row">
                <span>Volatility regime</span>
                <strong>Awaiting data</strong>
              </div>
              <div className="mini-row">
                <span>Liquidity / spread check</span>
                <strong>Not connected</strong>
              </div>
              <div className="mini-row">
                <span>Strategy readiness</span>
                <strong style={{"color": "var(--gold)"}}>No trade</strong>
              </div>
            </div>
          </section>
        </div>
        <div className="stack">
          <section className="card">
            <div className="section-head">
              <h2>AI Signal Engine</h2>
              <span className="tag">Demo preview</span>
            </div>
            <div className="signal">
              <div className="signal-top">
                <strong>NIFTY · CE Setup</strong>
                <span className="signal-badge">EXAMPLE ONLY</span>
              </div>
              <p>Example of a bullish trend-continuation setup with price above VWAP and a confirmation candle. This is not a current trading recommendation.</p>
              <div className="confidence">
                <span>Illustrative pattern score</span>
                <strong>74 / 100</strong>
              </div>
              <div className="progress" aria-hidden="true">
                <div>
                </div>
              </div>
              <DemoButton className="signal-button" message="Order preview requires a verified contract, quote, and backend risk approval.">Preview Paper Order</DemoButton>
            </div>
            <div className="mini-row">
              <span>Execution permission</span>
              <strong style={{"color": "var(--gold)"}}>Disabled</strong>
            </div>
            <div className="mini-row">
              <span>Current AI model</span>
              <strong>Not trained</strong>
            </div>
            <div className="mini-row">
              <span>Risk engine</span>
              <strong className="positive">Demo limits</strong>
            </div>
          </section>
          <section className="card">
            <div className="section-head">
              <h2>Capital Protection</h2>
              <span className="tag">Risk rules</span>
            </div>
            <div className="mini-rows">
              <div className="mini-row">
                <span>Maximum planned risk / trade</span>
                <strong>₹100</strong>
              </div>
              <div className="mini-row">
                <span>Daily loss threshold</span>
                <strong>₹200</strong>
              </div>
              <div className="mini-row">
                <span>Maximum trades / day</span>
                <strong>3</strong>
              </div>
              <div className="mini-row">
                <span>Maximum positions</span>
                <strong>1</strong>
              </div>
              <div className="mini-row">
                <span>Overnight exposure</span>
                <strong>Disabled</strong>
              </div>
            </div>
            <DemoButton className="chip danger full-action" message="The demo has no running trading agent.">⏹ Emergency Kill Switch (Demo)</DemoButton>
          </section>
        </div>
        <section className="card table-card">
          <div className="section-head">
            <h2>Research Watchlist</h2>
            <span className="tag">Placeholder instruments · No live quotes</span>
          </div>
          <TableScroll label="Research watchlist table">
            <table>
              <thead>
                <tr>
                  <th>INSTRUMENT</th>
                  <th>MARKET</th>
                  <th>DATA STATUS</th>
                  <th>AI STATUS</th>
                  <th>RISK DECISION</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    <b>NIFTY 50</b>
                  </td>
                  <td>Index</td>
                  <td>Not connected</td>
                  <td>Waiting for model</td>
                  <td>
                    <span className="status wait">NO TRADE</span>
                  </td>
                </tr>
                <tr>
                  <td>
                    <b>BANK NIFTY</b>
                  </td>
                  <td>Index</td>
                  <td>Not connected</td>
                  <td>Waiting for model</td>
                  <td>
                    <span className="status wait">NO TRADE</span>
                  </td>
                </tr>
                <tr>
                  <td>
                    <b>NIFTY OPTIONS</b>
                  </td>
                  <td>F&amp;O</td>
                  <td>Option chain unavailable</td>
                  <td>Waiting for model</td>
                  <td>
                    <span className="status wait">NO TRADE</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </TableScroll>
        </section>
        <section className="card table-card">
          <div className="section-head"><h2>Paper Account Activity</h2><span className="tag">Demo baseline</span></div>
          <div className="feature-grid">
            <div className="mini-rows">
              <div className="mini-row"><span>Buying power</span><strong>₹10,000.00</strong></div>
              <div className="mini-row"><span>Realized P&amp;L</span><strong>₹0.00</strong></div>
              <div className="mini-row"><span>Unrealized P&amp;L</span><strong>₹0.00</strong></div>
              <div className="mini-row"><span>Monthly P&amp;L</span><strong>₹0.00</strong></div>
            </div>
            <div className="mini-rows">
              <div className="mini-row"><span>Active strategy</span><strong>None selected</strong></div>
              <div className="mini-row"><span>Agent status</span><strong>Stopped</strong></div>
              <div className="mini-row"><span>Daily risk used</span><strong>₹0 of ₹200</strong></div>
              <div className="mini-row"><span>Recent trades</span><strong>No paper trades yet</strong></div>
            </div>
          </div>
        </section>
      </div>
    </>
  );
}
