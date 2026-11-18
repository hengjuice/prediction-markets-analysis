import { useDialog } from "../hooks/useDialog";
import { useState } from "react";
import OrderDuration from "./OrderDuration";
import { initialExpiry, expiryValid, type Duration } from "./orderDurationRules";
import LimitOrderRules from "./LimitOrderRules";
import LiveLimitPrices from "./LiveLimitPrices";
import type { OrderType } from "../api/client";
import type { LivePosition } from "../hooks/usePositionsSocket";
import { useQuote } from "../hooks/useQuote";
import QuotePanel from "./QuotePanel";
import ExecutionPreview, { LimitCostPreview } from "./ExecutionPreview";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

interface ExitModalProps {
  position: LivePosition;
  busy: boolean;
  checking?: boolean;
  error: string | null;
  onConfirm: (params: Duration & { orderType: OrderType; limitPrice?: number; maxSlippage?: number }) => void;
  onCancel: () => void;
}

export default function ExitModal({ position, busy, checking = false, error, onConfirm, onCancel }: ExitModalProps) {
  const dialogRef = useDialog(onCancel, busy);
  const [duration,setDuration]=useState<"GTC"|"GTD">("GTC");
  const [expiry,setExpiry]=useState(initialExpiry());
  const [maxSlippage, setMaxSlippage] = useState("3");
  const [orderType, setOrderType] = useState<OrderType>("market");
  const [limitPrice, setLimitPrice] = useState(
    position.best_bid !== undefined && position.best_bid !== null ? String(position.best_bid) : ""
  );

  const { quote, loading, error: quoteError } = useQuote(position.token_id, "sell", orderType === "market" ? position.shares : 0);

  const canConfirm = orderType === "market" || Number(limitPrice)>0&&Number(limitPrice)<1&&expiryValid(duration,expiry);

  return (
    <div className="modal-backdrop">
      <div className="modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Exit position">
        <h3>Exit position</h3>
        <p>
          Sell {position.shares.toFixed(4)} shares of:
          {"\n"}
          {position.market}
        </p>

        <div className="order-type-toggle">
          <button disabled={busy||checking} className={orderType === "market" ? "active" : ""} onClick={() => setOrderType("market")}>
            Market
          </button>
          <button disabled={busy||checking} className={orderType === "limit" ? "active" : ""} onClick={() => setOrderType("limit")}>
            Limit
          </button>
        </div>

        {orderType==="limit"&&<OrderDuration value={duration} expiry={expiry} disabled={busy||checking} onChange={setDuration} onExpiry={setExpiry}/>}
        {orderType==="market"&&<p className="muted">Fill-or-kill (FOK): fill all shares immediately or cancel.</p>}
        {orderType === "market" ? <QuotePanel quote={quote} loading={loading} error={quoteError} side="sell" />
          : <LiveLimitPrices tokenId={position.token_id} side="sell" limitPrice={Number(limitPrice)}
              disabled={busy} onSelectPrice={(price) => setLimitPrice(String(price))} />}


        {orderType === "limit" && (
          <div className="field-grid" style={{ marginTop: "0.6rem" }}>
            <label>
              Limit price
              <input disabled={busy||checking}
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
            This places a limit sell order at <strong>{limitPrice || "--"}</strong>. It may not fill
            immediately — it will sit on the book until it does, until cancelled or its selected expiry.
          </p>
        )}

        {orderType === "market" && <><ExecutionPreview token={position.token_id} side="sell" amount={position.shares} />
          <label>Pre-submit slippage tolerance (%)<input disabled={busy||checking} type="number" min="0" max="100" step="0.1" value={maxSlippage} onChange={e => setMaxSlippage(e.target.value)} /></label></>}
        {orderType === "limit" && <><LimitOrderRules tokenId={position.token_id} /><LimitCostPreview token={position.token_id} side="sell" price={Number(limitPrice)} shares={position.shares} /></>}

        {error && <p className="inline-error">{error}</p>}

        <div className="modal-actions">
          <button className="btn" onClick={onCancel} disabled={busy}>
            {checking ? "Close ticket" : "Cancel"}
          </button>
          <button
            className="btn btn-danger"
            onClick={() => onConfirm({ orderType, timeInForce:orderType==="limit"?duration:undefined, expiration:orderType==="limit"&&duration==="GTD"?Math.floor(new Date(expiry).getTime()/1000):undefined, maxSlippage: orderType === "market" ? Number(maxSlippage)/100 : undefined, limitPrice: orderType === "limit" ? Number(limitPrice) : undefined })}
            disabled={busy || checking || !canConfirm || !Number.isFinite(Number(maxSlippage)) || Number(maxSlippage) < 0 || Number(maxSlippage) > 100}
          >
            {checking ? "Checking order status…" : busy ? "Placing order…" : orderType === "limit" ? "Place limit sell" : "Place sell order"}
          </button>
        </div>
      </div>
    </div>
  );
}
