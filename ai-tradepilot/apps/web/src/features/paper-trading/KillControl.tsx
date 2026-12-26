"use client";

import { useState, type FormEvent } from "react";
import { browserApi } from "@/lib/api-client";
import { marketTimestamp } from "@/lib/market-contracts";
import { paperError, usePaper, usePaperQuery } from "./PaperContext";

export function KillControl() {
  const settings = usePaperQuery(browserApi.paperRisk);
  const { csrf, refresh } = usePaper();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const risk = settings.data;

  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!risk || busy) return;
    const reason = String(new FormData(event.currentTarget).get("reason")).trim();
    if (!reason) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await browserApi.setPaperKill(csrf, !risk.killed, reason);
      setMessage(result.killed ? "New entries blocked. Existing positions remain open until filled exits." : "Entry block released.");
      refresh();
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  return <section className="card feature-card">
    <h2>Emergency Kill Switch</h2>
    {risk ? <>
      <p>{risk.killed ? "Active · New entries blocked" : "Inactive"}</p>
      {risk.kill_at && <p className="muted-note">{marketTimestamp(risk.kill_at)} · {risk.kill_reason}</p>}
      <form onSubmit={change} className="field">
        <label>Reason <input name="reason" required minLength={1} maxLength={300} /></label>
        <button className={risk.killed ? "chip" : "chip danger"} disabled={busy}>
          {risk.killed ? "Explicitly re-enable entries" : "Block new entries"}
        </button>
      </form>
    </> : <p role="status">{settings.error ?? "Loading kill switch…"}</p>}
    {message && <p role="status">{message}</p>}
  </section>;
}
