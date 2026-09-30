import { useState } from "react";
import type { LivePendingOrder } from "../hooks/usePositionsSocket";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

interface EditOrderModalProps {
  order: LivePendingOrder;
  busy: boolean;
  error: string | null;
  onConfirm: (params: { price?: number; size?: number; stopLoss?: number; takeProfit?: number }) => void;
  onCancel: () => void;
}

export default function EditOrderModal({ order, busy, error, onConfirm, onCancel }: EditOrderModalProps) {
  const [price, setPrice] = useState(String(order.price));
  const [size, setSize] = useState(String(order.size));
  const [stopLoss, setStopLoss] = useState(order.stop_loss !== null ? String(order.stop_loss) : "");
  const [takeProfit, setTakeProfit] = useState(order.take_profit !== null ? String(order.take_profit) : "");

  const canEditRisk = order.purpose === "open";

  const priceChanged = Number(price) !== order.price;
  const sizeChanged = Number(size) !== order.size;
  const stopLossChanged = canEditRisk && stopLoss !== "" && Number(stopLoss) !== order.stop_loss;
  const takeProfitChanged = canEditRisk && takeProfit !== "" && Number(takeProfit) !== order.take_profit;

  const priceValid = !priceChanged || (Number(price) > 0 && Number(price) < 1);
  const sizeValid = !sizeChanged || Number(size) > 0;
  const anyChanged = priceChanged || sizeChanged || stopLossChanged || takeProfitChanged;
  const canConfirm = anyChanged && priceValid && sizeValid;

  const requiresReplace = priceChanged || sizeChanged;

  return (
    <div className="modal-backdrop">
      <div className="modal">
        <h3>Edit order</h3>
        <p>
          {order.side === "buy" ? "Buy" : "Sell"} order for:
          {"\n"}
          {order.question} {order.outcome ? `[${order.outcome}]` : ""}
        </p>

        <div className="quote-panel" style={{ marginTop: "0.4rem" }}>
          <div className="quote-row">
            <span>Best bid</span>
            <span>{order.best_bid != null ? order.best_bid.toFixed(4) : "--"}</span>
          </div>
          <div className="quote-row">
            <span>Best ask</span>
            <span>{order.best_ask != null ? order.best_ask.toFixed(4) : "--"}</span>
          </div>
          <div className="quote-row quote-row-highlight">
            <span>Current price</span>
            <span>{order.current_price != null ? order.current_price.toFixed(4) : "--"}</span>
          </div>
          <div className="quote-row">
            <span>Your order</span>
            <span>
              {order.side} {order.size.toFixed(4)} @ {order.price.toFixed(4)}
            </span>
          </div>
        </div>

        <div className="field-grid" style={{ marginTop: "0.6rem" }}>
          <label>
            Price
            <input type="number" step="0.001" min="0.001" max="0.999" value={price} onChange={(e) => setPrice(e.target.value)} />
          </label>
          <label>
            Size
            <input type="number" step="0.0001" min="0.0001" value={size} onChange={(e) => setSize(e.target.value)} />
          </label>
        </div>

        {canEditRisk && (
          <div className="field-grid" style={{ marginTop: "0.6rem" }}>
            <label>
              Stop-loss (fraction)
              <input type="number" step="0.01" min="0" max="1" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} />
            </label>
            <label>
              Take-profit (fraction)
              <input type="number" step="0.01" min="0" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} />
            </label>
          </div>
        )}
        {!canEditRisk && (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            Stop-loss/take-profit apply to the position, not this exit order — adjust them from Open Positions
            instead.
          </p>
        )}

        {requiresReplace ? (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            The exchange has no in-place amend for price/size — this cancels the resting order and places a new
            one with the updated terms.
          </p>
        ) : (
          (stopLossChanged || takeProfitChanged) && (
            <p className="muted" style={{ marginTop: "0.5rem" }}>
              Stop-loss/take-profit are only applied once this order fills — this updates them locally with no
              exchange call.
            </p>
          )
        )}

        {error && <p className="inline-error">{error}</p>}

        <div className="modal-actions">
          <button className="btn" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button
            className="btn btn-primary"
            onClick={() =>
              onConfirm({
                price: priceChanged ? Number(price) : undefined,
                size: sizeChanged ? Number(size) : undefined,
                stopLoss: stopLossChanged ? Number(stopLoss) : undefined,
                takeProfit: takeProfitChanged ? Number(takeProfit) : undefined,
              })
            }
            disabled={busy || !canConfirm}
          >
            {busy ? "Saving…" : requiresReplace ? "Replace order" : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}
