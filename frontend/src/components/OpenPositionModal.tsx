import { useState } from "react";
import type { MarketOutcome, MarketSummary, OrderType } from "../api/client";
import { useQuote } from "../hooks/useQuote";
import QuotePanel from "./QuotePanel";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

interface OpenPositionModalProps {
  market: MarketSummary;
  outcome: MarketOutcome;
  defaultStake: number;
  defaultStopLoss: number;
  defaultTakeProfit: number;
  busy: boolean;
  error: string | null;
  onConfirm: (params: {
    orderType: OrderType;
    stake?: number;
    shares?: number;
    limitPrice?: number;
    stopLoss: number;
    takeProfit: number;
  }) => void;
  onCancel: () => void;
}

export default function OpenPositionModal({
  market,
  outcome,
  defaultStake,
  defaultStopLoss,
  defaultTakeProfit,
  busy,
  error,
  onConfirm,
  onCancel,
}: OpenPositionModalProps) {
  const [orderType, setOrderType] = useState<OrderType>("market");
  const [sizeMode, setSizeMode] = useState<"stake" | "shares">("stake");
  const [stake, setStake] = useState(String(defaultStake));
  const [shares, setShares] = useState("");
  const [limitPrice, setLimitPrice] = useState(outcome.price !== null ? String(outcome.price) : "");
  const [stopLoss, setStopLoss] = useState(String(defaultStopLoss));
  const [takeProfit, setTakeProfit] = useState(String(defaultTakeProfit));

  const referencePrice = outcome.price ?? 0;
  const previewAmount =
    sizeMode === "stake"
      ? Number(stake) || 0
      : (Number(shares) || 0) * referencePrice;

  const { quote, loading: quoteLoading, error: quoteError } = useQuote(
    outcome.token_id,
    "buy",
    orderType === "market" ? previewAmount : Number(shares) || 0
  );

  const effectiveStake = sizeMode === "stake" ? Number(stake) : null;
  const effectiveShares = sizeMode === "shares" ? Number(shares) : null;
  const canConfirm =
    orderType === "market"
      ? (effectiveStake && effectiveStake > 0) || (effectiveShares && effectiveShares > 0)
      : effectiveShares && effectiveShares > 0 && Number(limitPrice) > 0;

  function handleConfirm() {
    onConfirm({
      orderType,
      stake: sizeMode === "stake" ? Number(stake) : undefined,
      shares: sizeMode === "shares" ? Number(shares) : undefined,
      limitPrice: orderType === "limit" ? Number(limitPrice) : undefined,
      stopLoss: Number(stopLoss),
      takeProfit: Number(takeProfit),
    });
  }

  return (
    <div className="modal-backdrop">
      <div className="modal">
        <h3>Open position</h3>
        <p>
          {outcome.question}
          {market.question !== outcome.question ? `\n(part of: ${market.question})` : ""}
          {"\n"}Outcome: <strong>{outcome.outcome}</strong> @ {outcome.price?.toFixed(4) ?? "--"}
        </p>

        <div className="order-type-toggle">
          <button className={orderType === "market" ? "active" : ""} onClick={() => setOrderType("market")}>
            Market
          </button>
          <button
            className={orderType === "limit" ? "active" : ""}
            onClick={() => {
              setOrderType("limit");
              setSizeMode("shares");
            }}
          >
            Limit
          </button>
        </div>

        {orderType === "market" && (
          <div className="order-type-toggle">
            <button className={sizeMode === "stake" ? "active" : ""} onClick={() => setSizeMode("stake")}>
              Size by $
            </button>
            <button className={sizeMode === "shares" ? "active" : ""} onClick={() => setSizeMode("shares")}>
              Size by shares
            </button>
          </div>
        )}

        <div className="field-grid">
          {sizeMode === "stake" && orderType === "market" ? (
            <label>
              Stake ($)
              <input type="number" step="0.5" min="0.5" value={stake} onChange={(e) => setStake(e.target.value)} />
            </label>
          ) : (
            <label>
              Shares
              <input type="number" step="0.01" min="0.01" value={shares} onChange={(e) => setShares(e.target.value)} />
            </label>
          )}
          {orderType === "limit" && (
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
          )}
          <label>
            Stop-loss (fraction)
            <input type="number" step="0.01" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} />
          </label>
          <label>
            Take-profit (fraction)
            <input type="number" step="0.01" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} />
          </label>
        </div>

        {orderType === "market" && <QuotePanel quote={quote} loading={quoteLoading} error={quoteError} side="buy" />}

        {orderType === "market" && sizeMode === "shares" && (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            Market orders execute by dollar amount, not exact shares — this will spend approximately{" "}
            <strong>${previewAmount.toFixed(2)}</strong> based on the current price; actual shares filled may vary
            slightly with slippage. For an exact share count, use a limit order instead.
          </p>
        )}
        {orderType === "limit" && (
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            This places a GTC limit order for exactly <strong>{shares || "0"}</strong> shares at{" "}
            <strong>{limitPrice || "--"}</strong>. It may not fill immediately — it will sit on the book until it
            does, or until you cancel it from Open Orders.
          </p>
        )}
        {orderType === "market" && (
          <p className="muted" style={{ marginTop: "0.35rem" }}>
            This places a real market buy order. This cannot be undone.
          </p>
        )}

        {error && <p className="inline-error">{error}</p>}

        <div className="modal-actions">
          <button className="btn" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button className="btn btn-danger" onClick={handleConfirm} disabled={busy || !canConfirm}>
            {busy ? "Placing order…" : orderType === "limit" ? "Place limit order" : "Place buy order"}
          </button>
        </div>
      </div>
    </div>
  );
}
