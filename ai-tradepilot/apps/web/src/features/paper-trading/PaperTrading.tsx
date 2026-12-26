"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { TableScroll } from "@/components/ui/TableScroll";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import { formatPaperMoney, type PaperAccount } from "@/lib/paper-account";
import { paperError, usePaper, usePaperQuery } from "./PaperContext";

export function PaperTrading({ account }: { account: PaperAccount | null }) {
  const summary = usePaperQuery(browserApi.summary);
  const positions = usePaperQuery(browserApi.paperPositions);
  const orders = usePaperQuery(browserApi.paperOrders);
  const { csrf, refresh } = usePaper();
  const keys = useRef(new Map<string, string>());
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const data = summary.data ?? (summary.error ? null : account);

  async function close(id: string) {
    if (busy) return;
    const key = keys.current.get(id) ?? crypto.randomUUID();
    keys.current.set(id, key);
    setBusy(true);
    setMessage("");
    try {
      const order = await browserApi.closePaper(csrf, id, key);
      keys.current.delete(id);
      setMessage(order.status === "filled" ? "Simulated exit filled." : `Exit requires executable depth (${order.rejection}).`);
      refresh();
    } catch (error) {
      setMessage(`${paperError(error)} Retrying will check the same request.`);
    } finally {
      setBusy(false);
    }
  }

  return <div className="stack">
    <section className="card feature-card">
      <div className="section-head"><h2>Virtual Account</h2><Link href="/options-chain" className="chip">Open options chain</Link></div>
      <div className="list-lines">
        <div>Available cash <span>{formatPaperMoney(data?.available_cash)}</span></div>
        <div>Reserved buying power <span>{formatPaperMoney(data?.reserved_buying_power)}</span></div>
        <div>Position market value <span>{formatPaperMoney(data?.position_market_value)}</span></div>
        <div>Estimated charges paid <span>{formatPaperMoney(data?.charges)}</span></div>
      </div>
      {summary.error && <p role="status">{summary.error}</p>}
    </section>
    <section className="card feature-card">
      <h2>Open Positions</h2>
      {positions.data ? (positions.data.length ? positions.data.map((position) => <article key={position.id}>
        <div className="list-lines">
          <div>{position.symbol}<span>{position.quantity} units</span></div>
          <div>Entry price <span>{formatPaperMoney(position.entry_price)} · {marketTimestamp(position.opened_at)}</span></div>
          <div>Last verified bid <span>{formatPaperMoney(position.mark)} · {marketTimestamp(position.marked_at)}</span></div>
          <div>Stop-loss <span>{formatPaperMoney(position.stop)}</span></div>
          <div>Target <span>{position.target ? formatPaperMoney(position.target) : "—"}</span></div>
          <div>Unrealized P&amp;L <span>{formatPaperMoney(position.unrealized_pnl ?? undefined)}</span></div>
          <div>Session exit due <span>{marketTimestamp(position.exit_due_at)}</span></div>
        </div>
        {position.exit_required && <p role="status">Exit required · {position.exit_required.replaceAll("_", " ")}</p>}
        <button type="button" className="chip" disabled={busy} onClick={() => void close(position.id)}>Close paper position</button>
      </article>) : <p>No open paper positions.</p>) : <p role="status">{positions.error ?? "Loading positions…"}</p>}
      {message && <p role="status">{message}</p>}
    </section>
    <section className="card">
      <div className="section-head"><h2>Order and Fill History</h2></div>
      {orders.data?.length ? <TableScroll label="Paper orders"><table>
        <thead><tr><th>Time (IST)</th><th>Instrument</th><th>Side</th><th>Quantity</th><th>Status</th><th>Fill</th><th>Est. charges</th></tr></thead>
        <tbody>{orders.data.map((order) => <tr key={order.id}>
          <td>{marketTimestamp(order.created_at)}</td><td>{order.instrument_key}</td>
          <td>{order.side}</td><td>{order.quantity ?? "—"}</td><td>{order.rejection ?? order.status}</td>
          <td>{order.fill ? formatPaperMoney(order.fill.price) : "—"}</td>
          <td>{order.fill ? formatPaperMoney(order.fill.charges) : "—"}</td>
        </tr>)}</tbody>
      </table></TableScroll> : <p role="status">{orders.error ?? (orders.data ? "No paper orders yet." : "Loading orders…")}</p>}
    </section>
  </div>;
}
