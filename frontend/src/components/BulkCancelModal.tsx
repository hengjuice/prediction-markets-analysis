import { useDialog } from "../hooks/useDialog";
import { useState } from "react";
import type { LivePendingOrder } from "../hooks/usePositionsSocket";
import type { BulkCancellationResult } from "../api/client";

export type BulkCancelRequest = { mode: "selected"; orderIds: number[] }
  | { mode: "market"; market: string; assetId?: string };

export default function BulkCancelModal({ mode, orders, busy, error, result, onConfirm, onClose }: {
  mode: "selected" | "market"; orders: LivePendingOrder[]; busy: boolean; error: string | null;
  result: BulkCancellationResult | null; onConfirm: (request: BulkCancelRequest) => void; onClose: () => void;
}) {
  const dialogRef = useDialog(onClose, busy);
  const markets = [...new Map(orders.filter((o) => o.condition_id).map((o) => [o.condition_id!, o])).values()];
  const [market, setMarket] = useState(markets[0]?.condition_id ?? "");
  const [assetId, setAssetId] = useState("");
  const marketOrders = orders.filter((o) => o.condition_id === market);
  const outcomes = [...new Map(marketOrders.map((o) => [o.token_id, o])).values()];
  const preview = mode === "selected" ? orders : marketOrders.filter((o) => !assetId || o.token_id === assetId);
  const valid = mode === "selected" ? orders.length > 0 && orders.length <= 100 : !!market;
  return <div className="modal-backdrop"><div className="modal bulk-cancel-modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="bulk-cancel-title">
    <h3 id="bulk-cancel-title">{result ? "Cancellation results" : mode === "selected" ? "Cancel selected orders?" : "Cancel orders for a market?"}</h3>
    {result ? <>
      <p>Final states: {result.counts.cancelled} cancelled · {result.counts.filled} filled · {result.counts.not_cancelled} not cancelled · {result.counts.unconfirmed} unconfirmed · {result.counts.not_found} not found.</p>
      {result.warning && <p className="inline-error">{result.warning}</p>}
      <div className="bulk-order-list">
        {result.results.map((row, index) => <div className="bulk-order-row" key={`${row.id}:${index}`}>
          <strong>{row.question}{row.outcome ? ` [${row.outcome}]` : ""}</strong>
          <span>{row.status.replaceAll("_", " ")} · {row.message}</span>
          {row.additional_filled_size > 0 && <span>Newly reconciled fill: {row.additional_filled_size.toFixed(6)} shares</span>}
        </div>)}
      </div>
      <p className="muted">Unconfirmed orders remain open locally until their final fills can be verified. Check their status before retrying.</p>
    </> : <>
      {mode === "market" && <div className="field-grid">
        <label>Market<select value={market} disabled={busy} onChange={(e) => { setMarket(e.target.value); setAssetId(""); }}>
          {markets.map((o) => <option key={o.condition_id} value={o.condition_id!}>{o.question} ({o.condition_id!.slice(-8)})</option>)}
        </select></label>
        <label>Outcome<select value={assetId} disabled={busy} onChange={(e) => setAssetId(e.target.value)}>
          <option value="">All outcomes</option>
          {outcomes.map((o) => <option key={o.token_id} value={o.token_id}>{o.outcome || `Token ${o.token_id.slice(0, 16)}`}</option>)}
        </select></label>
      </div>}
      <p>{preview.length} currently known open order{preview.length === 1 ? "" : "s"}:</p>
      <div className="bulk-order-list">{preview.map((o) => <div className="bulk-order-row" key={o.id}>
        <strong>{o.question}{o.outcome ? ` [${o.outcome}]` : ""}</strong>
        <span>{o.side} · {Math.max(0, o.size - (o.filled_size ?? 0)).toFixed(6)} shares remaining @ {o.price.toFixed(4)}</span>
      </div>)}</div>
      {mode === "market" && <p className="muted">This cancels every exchange order matching the chosen market and outcome, including orders not shown here and orders placed outside this application.</p>}
      <p>Orders can fill while cancellation is in progress. Observed fills will be reconciled; cancellation does not undo trades or close held positions.</p>
      {error && <p className="inline-error">{error}</p>}
    </>}
    <div className="modal-actions">
      <button className="btn" disabled={busy} onClick={onClose}>{result ? "Close" : "Keep orders"}</button>
      {!result && <button className="btn btn-danger" disabled={busy || !valid} onClick={() => onConfirm(mode === "selected"
        ? { mode, orderIds: orders.map((o) => o.id) } : { mode, market, assetId: assetId || undefined })}>
        {busy ? "Cancelling and verifying…" : mode === "selected" ? `Cancel ${orders.length} selected orders` : "Cancel market orders"}
      </button>}
    </div>
  </div></div>;
}
