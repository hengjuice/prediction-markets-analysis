import { useDialog } from "../hooks/useDialog";
import { useEffect, useState } from "react";
import { api, type MarketOutcome, type MarketSummary, type OrderType } from "../api/client";
import OrderDuration from "./OrderDuration";
import { initialExpiry, expiryValid, type Duration } from "./orderDurationRules";
import ProtectionFields from "./ProtectionFields";
import LimitOrderRules from "./LimitOrderRules";
import LiveLimitPrices from "./LiveLimitPrices";
import { useQuote } from "../hooks/useQuote";
import QuotePanel from "./QuotePanel";
import ExecutionPreview, { LimitCostPreview } from "./ExecutionPreview";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

interface OpenPositionModalProps {
  market: MarketSummary; outcome: MarketOutcome;
  defaultStake: number; defaultStopLoss: number; defaultTakeProfit: number;
  busy: boolean; checking?: boolean; error: string | null;
  onConfirm: (params: Duration & {
    trailingStop?: number; stopLossEnabled?:boolean; takeProfitEnabled?:boolean;
    side: "buy" | "sell"; orderType: OrderType; stake?: number; shares?: number;
    limitPrice?: number; stopLoss?: number; takeProfit?: number; maxSlippage?: number;
  }) => void;
  onCancel: () => void;
}

export default function OpenPositionModal({ market, outcome, defaultStake, defaultStopLoss,
  defaultTakeProfit, busy, checking = false, error, onConfirm, onCancel }: OpenPositionModalProps) {
  const dialogRef = useDialog(onCancel, busy);
  const [duration,setDuration]=useState<"GTC"|"GTD">("GTC");
  const [expiry,setExpiry]=useState(initialExpiry());
  const [trail,setTrail]=useState("");
  const [maxSlippage, setMaxSlippage] = useState("3");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [orderType, setOrderType] = useState<OrderType>("market");
  const [sizeMode, setSizeMode] = useState<"stake" | "shares">("stake");
  const [stake, setStake] = useState(String(defaultStake));
  const [shares, setShares] = useState("");
  const [limitPrice, setLimitPrice] = useState(outcome.price !== null ? String(outcome.price) : "");
  const [stopEnabled,setStopEnabled]=useState(true);
  const [profitEnabled,setProfitEnabled]=useState(true);
  const [stopLoss, setStopLoss] = useState(String(defaultStopLoss*100));
  const [takeProfit, setTakeProfit] = useState(String(defaultTakeProfit*100));
  const [holdingResult, setHoldingResult] = useState<{
    token: string; available?: number; reserved?: number; error?: string;
  } | null>(null);

  useEffect(() => {
    if (side !== "sell") return;
    let cancelled = false;
    api.holdings(outcome.token_id).then((data) => {
      if (!cancelled) setHoldingResult({ token: outcome.token_id, available: data.available_shares, reserved: data.reserved_shares });
    }).catch((err) => {
      if (!cancelled) setHoldingResult({ token: outcome.token_id, error: err instanceof Error ? err.message : String(err) });
    });
    return () => { cancelled = true; };
  }, [side, outcome.token_id]);

  const referencePrice = orderType === "limit" ? Number(limitPrice) : outcome.price ?? 0;
  const enteredSize = sizeMode === "stake" ? Number(stake) : Number(shares);
  const previewShares = sizeMode === "shares" ? enteredSize
    : referencePrice > 0 ? Math.floor((enteredSize / referencePrice) * 1e6) / 1e6 : 0;
  const previewValue = sizeMode === "stake" ? enteredSize : enteredSize * referencePrice;
  // Trading Desk buys by dollars and sells by shares for market execution.
  const quoteAmount = orderType === "market" ? (side === "buy" ? previewValue : previewShares) : 0;
  const { quote, loading: quoteLoading, error: quoteError } = useQuote(outcome.token_id, side, quoteAmount);
  const holding = holdingResult?.token === outcome.token_id ? holdingResult : null;
  const sizeValid = Number.isFinite(enteredSize) && enteredSize > 0 && previewShares > 0;
  const priceValid = orderType === "market" || (Number(limitPrice) > 0 && Number(limitPrice) < 1);
  const riskValid = side === "sell" || ((!stopEnabled||Number.isFinite(Number(stopLoss))&&Number(stopLoss)>0&&Number(stopLoss)<100)&&(!profitEnabled||Number.isFinite(Number(takeProfit))&&Number(takeProfit)>0));
  const holdingValid = side === "buy" || (holding?.available !== undefined && previewShares <= holding.available);
  const canConfirm = (orderType!=="limit"||expiryValid(duration,expiry)) && (side!=="buy"||trail===""||Number(trail)>0&&Number(trail)<100) && sizeValid && priceValid && riskValid && holdingValid && Number(maxSlippage) >= 0 && Number(maxSlippage) <= 100;

  return <div className="modal-backdrop"><div className="modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="New order">
    <h3>Submit an order</h3>
    <p>{outcome.question}{market.question !== outcome.question ? `\n(part of: ${market.question})` : ""}
      {"\n"}Outcome: <strong>{outcome.outcome}</strong> · Last displayed price: {outcome.price?.toFixed(4) ?? "--"}</p>
    <div className="order-type-toggle">
      <button disabled={busy||checking} className={side === "buy" ? "active" : ""} onClick={() => setSide("buy")}>Buy</button>
      <button disabled={busy||checking} className={side === "sell" ? "active" : ""} onClick={() => setSide("sell")}>Sell</button>
    </div>
    <div className="order-type-toggle">
      <button disabled={busy||checking} className={orderType === "market" ? "active" : ""} onClick={() => setOrderType("market")}>Market</button>
      <button disabled={busy||checking} className={orderType === "limit" ? "active" : ""} onClick={() => setOrderType("limit")}>Limit</button>
    </div>
    <div className="order-type-toggle">
      <button disabled={busy||checking} className={sizeMode === "stake" ? "active" : ""} onClick={() => setSizeMode("stake")}>Size by $</button>
      <button disabled={busy||checking} className={sizeMode === "shares" ? "active" : ""} onClick={() => setSizeMode("shares")}>Size by shares</button>
    </div>
    {side === "sell" && <p className={holding?.error ? "inline-error" : "muted"}>
      {holding?.error ?? (holding?.available !== undefined
        ? `Available: ${holding.available.toFixed(6)} shares · Reserved in sell orders: ${(holding.reserved ?? 0).toFixed(6)}`
        : "Checking available shares…")}
      {holding?.available === 0 && " You need to own this outcome before selling it."}
    </p>}
    <div className="field-grid">
      {sizeMode === "stake" ? <label>{side === "buy" ? "Order value ($, before fees)" : "Target gross proceeds ($)"}
        <input disabled={busy||checking} type="number" step="0.01" min="0.01" value={stake} onChange={(e) => setStake(e.target.value)} /></label>
        : <label>Shares<input disabled={busy||checking} type="number" step="0.000001" min="0.000001" value={shares} onChange={(e) => setShares(e.target.value)} /></label>}
      {orderType === "limit" && <label>Limit price<input disabled={busy||checking} type="number" step="0.0001" min="0.0001" max="0.9999" value={limitPrice} onChange={(e) => setLimitPrice(e.target.value)} /></label>}

    </div>
    {side==="buy"&&<ProtectionFields stopLoss={stopLoss} takeProfit={takeProfit} stopEnabled={stopEnabled} profitEnabled={profitEnabled} trail={trail} disabled={busy||checking} onStopLoss={setStopLoss} onTakeProfit={setTakeProfit} onStopEnabled={setStopEnabled} onProfitEnabled={setProfitEnabled} onTrail={setTrail}/>}
    {orderType==="limit"&&<OrderDuration value={duration} expiry={expiry} disabled={busy||checking} onChange={setDuration} onExpiry={setExpiry}/>}
    {orderType==="market"&&<p className="muted">Fill-or-kill (FOK): the market order must fill in full immediately or be cancelled.</p>}
    {Number.isFinite(previewShares) && Number.isFinite(previewValue) && <p className="muted">
      Approximate size: {Math.max(0, previewShares).toFixed(6)} shares · Order value: ${Math.max(0, previewShares * referencePrice).toFixed(2)} before fees.
    </p>}
    {orderType === "market" && <>
      <QuotePanel quote={quote} loading={quoteLoading} error={quoteError} side={side} />
      <ExecutionPreview token={outcome.token_id} side={side} amount={quoteAmount} />
      <label>Pre-submit slippage tolerance (%)<input disabled={busy||checking} type="number" min="0" max="100" step="0.1" value={maxSlippage} onChange={e => setMaxSlippage(e.target.value)} /></label>
      <p className="muted">The server rechecks before submission. Market prices can still move after the check; use a limit for a price boundary.</p>
    </>}
    {orderType === "limit" ? <>
      <LiveLimitPrices tokenId={outcome.token_id} side={side} limitPrice={Number(limitPrice)}
        disabled={busy||checking} onSelectPrice={(price) => setLimitPrice(String(price))} />
      <LimitOrderRules tokenId={outcome.token_id} conditionId={outcome.condition_id} />
      <LimitCostPreview token={outcome.token_id} side={side} price={Number(limitPrice)} shares={previewShares} />
      <p className="muted">Resting maker fills have no taker fee; crossing fills may incur one. The market preview estimates current taker execution only.</p>
      <p className="muted">Dollar amounts are converted to shares at the limit price and rounded down to six decimals.
        A buy caps order value before fees; a sell targets gross proceeds at the limit price. A crossing buy can receive more shares at a better price.
        The limit stays open until filled, cancelled or its selected expiry.</p>
    </> : <p className="muted">Market buys execute by dollar amount; market sells execute by shares.
      Dollar-sized sells and share-sized buys use a live price to estimate the conversion, so the final amount can differ from this preview.</p>}
    {side === "sell" && holding?.available !== undefined && previewShares > holding.available && <p className="inline-error">Requested shares exceed the available holdings.</p>}
    <p className="muted">Confirming submits a real {orderType} {side} order.</p>
    {error && <p className="inline-error">{error}</p>}
    <div className="modal-actions">
      <button className="btn" onClick={onCancel} disabled={busy}>{checking ? "Close ticket" : "Cancel"}</button>
      <button className="btn btn-danger" disabled={busy || checking || !canConfirm} onClick={() => onConfirm({
        side, orderType, maxSlippage: orderType === "market" ? Number(maxSlippage) / 100 : undefined, stake: sizeMode === "stake" ? Number(stake) : undefined,
        shares: sizeMode === "shares" ? Number(shares) : undefined,
        limitPrice: orderType === "limit" ? Number(limitPrice) : undefined,
        stopLossEnabled:side==="buy"?stopEnabled:undefined, takeProfitEnabled:side==="buy"?profitEnabled:undefined,
        stopLoss: side === "buy" && stopEnabled ? Number(stopLoss)/100 : undefined,
        takeProfit: side === "buy" && profitEnabled ? Number(takeProfit)/100 : undefined,
        trailingStop: side==="buy"&&trail!==""?Number(trail)/100:undefined,
        timeInForce: orderType==="limit"?duration:undefined,
        expiration: orderType==="limit"&&duration==="GTD"?Math.floor(new Date(expiry).getTime()/1000):undefined,
      })}>{checking ? "Checking order status…" : busy ? "Placing order…" : `Place ${orderType} ${side}`}</button>
    </div>
  </div></div>;
}
