"use client";

import { TableScroll } from "@/components/ui/TableScroll";
import { browserApi } from "@/lib/api-client";
import { formatPaperMoney } from "@/lib/paper-account";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";

export function Performance() {
  const query = usePaperQuery(browserApi.paperPerformance);
  const data = query.data;
  if (!data) return <p role="status">{query.error ?? "Loading paper performance…"}</p>;
  return <div className="feature-grid">
    <section className="card feature-card">
      <h2>Performance Summary</h2>
      <div className="list-lines">
        <div>Realized P&amp;L <span>{formatPaperMoney(data.realized_pnl)}</span></div>
        <div>Unrealized P&amp;L <span>{formatPaperMoney(data.unrealized_pnl)}</span></div>
        <div>Closed trades <span>{data.closed_count}</span></div>
        <div>Win rate <span>{data.win_rate === null ? "—" : `${data.win_rate}%`}</span></div>
        <div>Average win <span>{data.average_win === null ? "—" : formatPaperMoney(data.average_win)}</span></div>
        <div>Average loss <span>{data.average_loss === null ? "—" : formatPaperMoney(data.average_loss)}</span></div>
        <div>Maximum drawdown <span>{data.max_drawdown === null ? "—" : formatPaperMoney(data.max_drawdown)}</span></div>
        <div>Estimated charges <span>{formatPaperMoney(data.charges)}</span></div>
      </div>
    </section>
    <section className="card feature-card wide">
      <h2>Daily Equity History (IST)</h2>
      {data.equity_history.length ? <TableScroll label="Daily paper equity"><table>
        <thead><tr><th>Trading day</th><th>Opening</th><th>Latest recorded</th><th>Entries</th></tr></thead>
        <tbody>{data.equity_history.map((point) => <tr key={point.day}>
          <td>{point.day}</td><td>{formatPaperMoney(point.opening_equity)}</td>
          <td>{formatPaperMoney(point.closing_equity)}</td><td>{point.entries}</td>
        </tr>)}</tbody>
      </table></TableScroll> : <p>No equity observations from paper trades yet.</p>}
    </section>
  </div>;
}
