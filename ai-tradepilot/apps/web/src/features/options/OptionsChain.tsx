import { TableScroll } from "@/components/ui/TableScroll";
import { DemoButton } from "@/components/ui/feedback";

export function OptionsChain() {
  return (
    <>
      <p className="section-intro">Options chain workspace with expiry, strikes, OI, IV, Greeks and bid/ask prices. Live data is not connected.</p>
      <section className="card">
        <div className="chart-toolbar">
          <select aria-label="Index">
            <option>NIFTY 50</option>
            <option>BANK NIFTY</option>
          </select>
          <select aria-label="Expiry" disabled>
            <option>Expiry: awaiting instrument master</option>
          </select>
          <DemoButton className="chip" message="Connect Upstox market data to load available option contracts.">Refresh chain</DemoButton>
        </div>
        <TableScroll label="Options chain table">
          <table>
            <thead>
              <tr>
                <th>CE BID</th>
                <th>CE ASK</th>
                <th>CE OI</th>
                <th>STRIKE</th>
                <th>PE OI</th>
                <th>PE BID</th>
                <th>PE ASK</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td colSpan={7} style={{"textAlign": "center", "color": "#91a3b6", "padding": "35px"}}>No verified options quotes available</td>
              </tr>
            </tbody>
          </table>
        </TableScroll>
      </section>
    </>
  );
}
