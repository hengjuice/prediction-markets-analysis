import { useDialog } from "../hooks/useDialog";
import { useState } from "react";
import type { LivePendingOrder } from "../hooks/usePositionsSocket";

export default function TrackOrderModal({ order, busy, error, onConfirm, onCancel }: {
  order: LivePendingOrder; busy: boolean; error: string | null;
  onConfirm: (stopLoss: number, takeProfit: number) => void; onCancel: () => void;
}) {
  const dialogRef = useDialog(onCancel, busy);
  const [stopLoss, setStopLoss] = useState("20");
  const [takeProfit, setTakeProfit] = useState("50");
  const stop = Number(stopLoss) / 100, target = Number(takeProfit) / 100;
  const valid = Number.isFinite(stop) && stop > 0 && stop < 1 && Number.isFinite(target) && target > 0;
  return <div className="modal-backdrop"><div className="modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Track order">
    <h3>Track this buy order?</h3>
    <p>{order.question} {order.outcome ? `[${order.outcome}]` : ""}</p>
    <p>Buy {order.size.toFixed(4)} shares at {order.price.toFixed(4)}.</p>
    <p>Once filled, this order will create a managed position. Automatic exits can sell it when live trading is enabled. This does not place a new order.</p>
    <div className="field-grid">
      <label>Stop-loss (%)<input type="number" min="0.01" max="99.99" step="0.01" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} /></label>
      <label>Take-profit (%)<input type="number" min="0.01" step="0.01" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} /></label>
    </div>
    <p className="muted">Only completely unfilled buy orders without an existing managed position can be tracked here. Sell orders remain unmanaged.</p>
    {error && <p className="inline-error">{error}</p>}
    <div className="modal-actions">
      <button className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
      <button className="btn btn-primary" disabled={busy || !valid} onClick={() => onConfirm(stop, target)}>{busy ? "Saving…" : "Enable position tracking"}</button>
    </div>
  </div></div>;
}
