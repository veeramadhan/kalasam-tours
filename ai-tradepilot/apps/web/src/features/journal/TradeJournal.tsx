"use client";

import { useState, type FormEvent } from "react";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import { formatPaperMoney } from "@/lib/paper-account";
import type { Position } from "@/lib/paper-contracts";
import { paperError, usePaper, usePaperQuery } from "@/features/paper-trading/PaperContext";

function JournalTrade({ trade }: { trade: Position }) {
  const { csrf, refresh } = usePaper();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      await browserApi.savePaperNote(csrf, trade.id, String(new FormData(event.currentTarget).get("notes")));
      setMessage("Notes saved.");
      refresh();
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }
  return <article className="card feature-card">
    <h2>{trade.symbol} · {trade.quantity} units</h2>
    <div className="list-lines">
      <div>Entry <span>{formatPaperMoney(trade.entry_price)} · {marketTimestamp(trade.opened_at)}</span></div>
      <div>Exit <span>{formatPaperMoney(trade.exit_price ?? undefined)} · {trade.closed_at && marketTimestamp(trade.closed_at)}</span></div>
      <div>Exit reason <span>{trade.exit_reason?.replaceAll("_", " ")}</span></div>
      <div>Estimated entry / exit charges <span>{formatPaperMoney(trade.entry_fee)} / {formatPaperMoney(trade.exit_fee ?? undefined)}</span></div>
      <div>Net P&amp;L <span>{formatPaperMoney(trade.net_pnl ?? undefined)}</span></div>
    </div>
    <form onSubmit={save} className="field">
      <label>Trade notes <textarea name="notes" maxLength={2000} defaultValue={trade.notes} /></label>
      <button className="chip" disabled={busy}>Save notes</button>
    </form>
    {message && <p role="status">{message}</p>}
  </article>;
}

export function TradeJournal() {
  const journal = usePaperQuery(browserApi.paperJournal);
  return <div className="stack">{journal.data?.length ? journal.data.map((trade) =>
    <JournalTrade key={trade.id} trade={trade} />) :
    <p role="status">{journal.error ?? (journal.data ? "No closed paper trades yet." : "Loading trade journal…")}</p>}</div>;
}
