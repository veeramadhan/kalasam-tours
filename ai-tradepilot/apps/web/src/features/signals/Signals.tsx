import { DemoButton } from "@/components/ui/feedback";

export function Signals() {
  return (
    <>
      <p className="section-intro">Inspect research signals, their evidence and risk decisions. No trained model is connected.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Signal Queue</h2>
          <div className="list-lines">
            <div>
              NIFTY 50
              <span>NO TRADE</span>
            </div>
            <div>
              BANK NIFTY
              <span>NO TRADE</span>
            </div>
            <div>
              Options CE / PE
              <span>Unavailable</span>
            </div>
          </div>
        </section>
        <section className="card feature-card">
          <h2>AI Explanation</h2>
          <p>No signal can be issued without fresh quotes, a validated strategy and contract-level risk checks.</p>
          <DemoButton className="chip" message="AI explanation requires a trained model and current data.">Explain current market</DemoButton>
        </section>
      </div>
    </>
  );
}
