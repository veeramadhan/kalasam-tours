import { TableScroll } from "@/components/ui/TableScroll";
import { DemoButton } from "@/components/ui/feedback";

export function TradeJournal() {
  return (
    <>
      <p className="section-intro">Record every simulated trade, strategy, entry reason, exit reason and outcome.</p>
      <section className="card">
        <div className="section-head">
          <h2>Trade Journal</h2>
          <DemoButton className="chip" message="Journal export becomes available after the backend is connected.">Export CSV</DemoButton>
        </div>
        <TableScroll label="Trade journal table">
          <table>
            <thead>
              <tr>
                <th>DATE</th>
                <th>CONTRACT</th>
                <th>STRATEGY</th>
                <th>ENTRY</th>
                <th>EXIT</th>
                <th>NET P&amp;L</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td colSpan={6} style={{"textAlign": "center", "color": "#91a3b6", "padding": "35px"}}>No simulated trades yet</td>
              </tr>
            </tbody>
          </table>
        </TableScroll>
      </section>
    </>
  );
}
