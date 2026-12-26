"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { browserApi } from "@/lib/api-client";
import { formatPaperMoney } from "@/lib/paper-account";
import type { Entry, Estimate } from "@/lib/paper-contracts";
import { paperError, usePaper } from "./PaperContext";

export type ContractChoice = { key: string; label: string; lot: number };

export function OrderDialog({ contract, eligible, dismiss }: {
  contract: ContractChoice; eligible: boolean; dismiss: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { csrf, refresh } = usePaper();
  const [preview, setPreview] = useState<{ entry: Entry; estimate: Estimate; key: string }>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [uncertain, setUncertain] = useState(false);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  async function estimate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!eligible || busy || confirmed || uncertain) return;
    const fields = new FormData(event.currentTarget);
    const entry = {
      instrument_key: contract.key, quantity: Number(fields.get("quantity")),
      stop: String(fields.get("stop")), target: String(fields.get("target")) || null,
    };
    setBusy(true);
    setPreview(undefined);
    setMessage("");
    try {
      const estimate = await browserApi.previewPaper(csrf, entry);
      setPreview({ estimate, entry, key: crypto.randomUUID() });
    } catch (error) {
      setMessage(paperError(error));
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    if (!preview || busy || confirmed || (!eligible && !uncertain)) return;
    setBusy(true);
    setMessage("");
    try {
      const order = await browserApi.submitPaper(csrf, preview.entry, preview.key);
      setUncertain(false);
      setConfirmed(true);
      setMessage(order.status === "filled" ? "Simulated order filled." : `Order rejected (${order.rejection}).`);
      refresh();
    } catch (error) {
      setUncertain(true);
      setMessage(`${paperError(error)} Retry confirmation to check the same request.`);
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="card paper-dialog" aria-labelledby="paper-order-title"
    onCancel={(event) => { event.preventDefault(); if (!busy) dismiss(); }}>
    <div className="section-head"><h2 id="paper-order-title">Paper order · {contract.label}</h2>
      <button type="button" className="chip" disabled={busy} onClick={dismiss}>Close</button>
    </div>
    <p className="muted-note">Exchange lot size {contract.lot}. Preview estimates charges and risk. Confirmation revalidates current depth and limits.</p>
    <form onSubmit={estimate} onChange={() => { setPreview(undefined); setMessage(""); }}>
      <fieldset disabled={busy || confirmed || uncertain || !eligible} className="paper-fields">
        <label>Quantity <input type="number" name="quantity" min={contract.lot} step={contract.lot} defaultValue={contract.lot} required /></label>
        <label>Stop-loss (₹) <input type="number" name="stop" min="0.000001" step="any" required /></label>
        <label>Target (₹), optional <input type="number" name="target" min="0.000001" step="any" /></label>
        <button className="action">Preview paper order</button>
      </fieldset>
    </form>
    {preview && <div className="list-lines">
      <div>Estimated fill price<span>{formatPaperMoney(preview.estimate.price)}</span></div>
      <div>Estimated cost<span>{formatPaperMoney(preview.estimate.estimated_cost)}</span></div>
      <div>Estimated charges<span>{formatPaperMoney(preview.estimate.charges)}</span></div>
      <div>Planned risk<span>{formatPaperMoney(preview.estimate.planned_risk)}</span></div>
      <button type="button" className="action" disabled={busy || confirmed || (!eligible && !uncertain)} onClick={submit}>Confirm simulated buy</button>
    </div>}
    {!eligible && !confirmed && <p role="status">New entries are currently unavailable.</p>}
    {message && <p role="status">{message}</p>}
  </dialog>;
}
