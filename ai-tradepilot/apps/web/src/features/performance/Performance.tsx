
export function Performance() {
  return (
    <>
      <p className="section-intro">Performance and risk reporting for simulated trades.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Performance Summary</h2>
          <div className="list-lines">
            <div>
              Realized P&amp;L
              <span>₹0.00</span>
            </div>
            <div>
              Unrealized P&amp;L
              <span>₹0.00</span>
            </div>
            <div>
              Win rate
              <span>Insufficient data</span>
            </div>
            <div>
              Profit factor
              <span>Insufficient data</span>
            </div>
            <div>
              Maximum drawdown
              <span>Insufficient data</span>
            </div>
          </div>
        </section>
        <section className="card feature-card">
          <h2>Equity Curve</h2>
          <p>No trades have been simulated. Connect the paper engine to see real virtual-account performance.</p>
          <div style={{"height": "150px", "border": "1px dashed #34465b", "borderRadius": "10px", "display": "grid", "placeItems": "center", "color": "#728ba0", "fontSize": "12px"}}>Awaiting paper-trade history</div>
        </section>
      </div>
    </>
  );
}
