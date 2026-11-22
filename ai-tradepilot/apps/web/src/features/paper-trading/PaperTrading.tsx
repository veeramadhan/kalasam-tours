import { DemoButton } from "@/components/ui/feedback";

export function PaperTrading() {
  return (
    <>
      <p className="section-intro">Inspect an example order ticket and the starting virtual account.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Paper Order Preview</h2>
          <div className="field">
            <label htmlFor="order-contract">Contract</label>
            <input id="order-contract" value="No valid option contract loaded" readOnly />
          </div>
          <div className="field">
            <label htmlFor="order-action">Action</label>
            <select id="order-action">
              <option>BUY CE</option>
              <option>BUY PE</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="order-quantity">Quantity (actual lot required)</label>
            <input id="order-quantity" type="number" min={1} defaultValue="1" />
          </div>
          <DemoButton className="action" message="Order rejected: no verified contract, quote or paper execution engine.">Validate paper order</DemoButton>
        </section>
        <section className="card feature-card">
          <h2>Virtual Account</h2>
          <div className="list-lines">
            <div>
              Starting capital
              <span>₹10,000</span>
            </div>
            <div>
              Paper cash
              <span>₹10,000</span>
            </div>
            <div>
              Open positions
              <span>0</span>
            </div>
            <div>
              Completed orders
              <span>0</span>
            </div>
          </div>
          <p className="muted-note">These are initial demo values; no orders have been placed.</p>
        </section>
      </div>
    </>
  );
}
