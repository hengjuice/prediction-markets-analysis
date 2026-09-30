import { useState } from "react";
import type { OrderType } from "../api/client";
import type { LivePosition } from "../hooks/usePositionsSocket";
import { useQuote } from "../hooks/useQuote";
import QuotePanel from "./QuotePanel";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

interface ExitModalProps {
  position: LivePosition;
  busy: boolean;
  error: string | null;
  onConfirm: (params: { orderType: OrderType; limitPrice?: number }) => void;
  onCancel: () => void;
}

export default function ExitModal({ position, busy, error, onConfirm, onCancel }: ExitModalProps) {
  const [orderType, setOrderType] = useState<OrderType>("market");
  const [limitPrice, setLimitPrice] = useState(
    position.best_bid !== undefined && position.best_bid !== null ? String(position.best_bid) : ""
  );

  const { quote, loading, error: quoteError } = useQuote(position.token_id, "sell", position.shares);

  const canConfirm = orderType === "market" || Number(limitPrice) > 0;

  return (
    <div className="modal-backdrop">
      <div className="modal">
        <h3>Exit position</h3>
        <p>
          Sell {position.shares.toFixed(4)} shares of:
          {"\n"}
          {position.market}
        </p>

        <div className="order-type-toggle">
          <button className={orderType === "market" ? "active" : ""} onClick={() => setOrderType("market")}>
            Market
          </button>
          <button className={orderType === "limit" ? "active" : ""} onClick={() => setOrderType("limit")}>
            Limit
          </button>
        </div>

        <QuotePanel quote={quote} loading={loading} error={quoteError} side="sell" />

        {orderType === "limit" && (
          <div className="field-grid" style={{ marginTop: "0.6rem" }}>
            <label>
              Limit price
              <input
                type="number"
                step="0.001"
                min="0.001"
                max="0.999"
                value={limitPrice}
                onChange={(e) => setLimitPrice(e.target.value)}
              />
            </label>
          </div>
        )}

        {orderType === "market" ? (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            This places a real market sell order at whatever price the book gives — see the estimated fill above.
            This cannot be undone.
          </p>
        ) : (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            This places a GTC limit sell order at exactly <strong>{limitPrice || "--"}</strong>. It may not fill
            immediately — it will sit on the book until it does, or until you cancel it from Open Orders.
          </p>
        )}

        {error && <p className="inline-error">{error}</p>}

        <div className="modal-actions">
          <button className="btn" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button
            className="btn btn-danger"
            onClick={() => onConfirm({ orderType, limitPrice: orderType === "limit" ? Number(limitPrice) : undefined })}
            disabled={busy || !canConfirm}
          >
            {busy ? "Placing order…" : orderType === "limit" ? "Place limit sell" : "Place sell order"}
          </button>
        </div>
      </div>
    </div>
  );
}
