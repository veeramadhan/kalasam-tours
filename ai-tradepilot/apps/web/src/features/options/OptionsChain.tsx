"use client";

import { useCallback, useState } from "react";
import { TableScroll } from "@/components/ui/TableScroll";
import { useMarketQuery } from "@/features/markets/useMarketQuery";
import { OrderDialog, type ContractChoice } from "@/features/paper-trading/OrderDialog";
import { usePaperQuery } from "@/features/paper-trading/PaperContext";
import { browserApi } from "@/lib/api-client";
import { indexes, marketMessage, marketTimestamp, sessionLabels, type MarketIndex, type OptionLeg } from "@/lib/market-contracts";

const fields = [
  ["last_price", "LTP"], ["bid", "Bid"], ["ask", "Ask"], ["open_interest", "OI"],
  ["lot_size", "Lot size"], ["iv", "IV"], ["delta", "Delta"], ["gamma", "Gamma"],
  ["theta", "Theta"], ["vega", "Vega"],
] as const satisfies readonly (readonly [keyof OptionLeg, string])[];

export function OptionsChain() {
  const account = usePaperQuery(browserApi.summary);
  const [contract, setContract] = useState<ContractChoice>();
  const [index, setIndex] = useState<MarketIndex>("nifty");
  const [selected, setSelected] = useState("");
  const [refresh, setRefresh] = useState(0);
  const fetchInstruments = useCallback(
    (signal: AbortSignal) => browserApi.marketInstruments(index, signal), [index],
  );
  const catalog = useMarketQuery(`${index}:${refresh}`, fetchInstruments, 60000);
  const expiries = catalog?.data?.expiries ?? [];
  const expiry = expiries.includes(selected) ? selected : expiries[0] ?? "";
  const fetchOptions = useCallback(
    (signal: AbortSignal) => browserApi.marketOptions(index, expiry, signal), [index, expiry],
  );
  const result = useMarketQuery(expiry ? `${index}:${expiry}:${refresh}` : "", fetchOptions, 20000);
  const data = result?.data;
  const error = catalog?.error ?? result?.error
    ?? (catalog?.data?.error ? marketMessage(catalog.data.error) : undefined)
    ?? (data?.error ? marketMessage(data.error) : undefined);
  const canEnter = data?.session === "open" && data.quality !== "stale" && !data.error && account.data?.execution_depth_supported
    && !account.data.entry_block;
  const entryMessage = account.error ?? (!account.data ? "Checking paper entry eligibility…"
    : !account.data.execution_depth_supported ? "Paper entries require verified exchange-timestamped Upstox depth."
    : account.data.entry_block ? `Paper entries blocked · ${account.data.entry_block.replaceAll("_", " ")}`
    : data?.session !== "open" ? "Paper entries require an open derivatives session."
    : data.quality === "stale" ? "Paper entries are disabled while option data is stale."
    : "Preview checks executable bid/ask freshness, estimated cost, and planned risk.");
  const status = error ?? (!catalog || (expiry && !result) ? "Loading options…"
    : data?.rows.length ? null : (expiry ? "No option quotes available for this expiry." : "No eligible expiries available."));

  return (
    <>
      <p className="section-intro">Inspect option premiums, open interest, and exchange lot sizes by index and expiry.</p>
      <section className="card">
        <div className="section-head">
          <h2>Option Quotes</h2>
          {(data || catalog?.data) && <span className="tag">Upstox</span>}
        </div>
        <div className="chart-toolbar">
          <select aria-label="Index" value={index} onChange={(event) => {
            const item = indexes.find(({ id }) => id === event.target.value);
            if (item) setIndex(item.id);
            setSelected("");
          }}>
            {indexes.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </select>
          <select aria-label="Expiry" value={expiry} disabled={!expiries.length}
            onChange={(event) => setSelected(event.target.value)}>
            {!expiries.length && <option value="">No expiries available</option>}
            {expiries.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
          <button type="button" className="chip" onClick={() => setRefresh((revision) => revision + 1)}>
            Refresh chain
          </button>
        </div>
        <p className="muted-note" role="status">{entryMessage}</p>
        <TableScroll label="Options chain table">
          <table className="option-quotes">
            <thead>
              <tr>
                <th scope="col">Strike</th><th scope="col">Paper entries</th>
                {["CE", "PE"].flatMap((side) => fields.map(([field, label]) => (
                  <th scope="col" key={`${side}:${field}`}>{side} {label}</th>
                )))}
              </tr>
            </thead>
            <tbody>
              {status ? (
                <tr><td colSpan={2 + fields.length * 2} className="market-empty" aria-live="polite">{status}</td></tr>
              ) : data?.rows.map(({ strike, call, put }) => (
                <tr key={strike}>
                  <th scope="row">{strike}</th>
                  <td>{([["CE", call], ["PE", put]] as const).map(([side, leg]) => leg && (
                    <button key={side} className="chip" type="button" aria-label={`Paper buy ${strike} ${side}`}
                      disabled={!canEnter || !leg.lot_size || !leg.bid || !leg.ask || Number(leg.bid) <= 0 || Number(leg.ask) < Number(leg.bid)}
                      onClick={() => { if (leg.lot_size) setContract({ key: leg.instrument_key, label: `${strike} ${side}`, lot: leg.lot_size }); }}>
                      Buy {side}
                    </button>
                  ))}</td>
                  {([["CE", call], ["PE", put]] as const).flatMap(([side, leg]) => fields.map(([field]) => (
                    <td key={`${side}:${field}`}>{leg?.[field] ?? "—"}</td>
                  )))}
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        {data && <div className="chart-footer">
          <span>{sessionLabels[data.session]}</span>
          {data.received_at && <span>{marketMessage(data.quality)}</span>}
          {data.received_at && (
            <span className="chart-source">Received {marketTimestamp(data.received_at)}</span>
          )}
        </div>}
      </section>
      {contract && <OrderDialog contract={contract} eligible={Boolean(canEnter)} dismiss={() => setContract(undefined)} />}
    </>
  );
}
