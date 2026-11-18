import { useMarketPrices } from "../hooks/useMarketPrices";
import "./QuotePanel.css";

export default function LiveLimitPrices({ tokenId, side, limitPrice, disabled, onSelectPrice }: {
  tokenId: string; side: "buy" | "sell"; limitPrice: number; disabled?: boolean;
  onSelectPrice: (price: number) => void;
}) {
  const { prices, error } = useMarketPrices(tokenId);
  const format = (value: number | null) => value === null ? "--" : value.toFixed(4);
  const crossing = prices && !error && Number.isFinite(limitPrice) && limitPrice > 0 && (
    side === "buy" ? prices.best_ask !== null && limitPrice >= prices.best_ask
      : prices.best_bid !== null && limitPrice <= prices.best_bid
  );
  return <div className="quote-panel" aria-label="Live limit-order prices">
    <div className="quote-row"><strong>Live market prices · {prices?.source === "websocket" ? "Streaming" : "REST fallback"}</strong>
      <span className="muted">{prices ? `Fetched ${new Date(prices.fetched_at).toLocaleTimeString()}` : "Loading…"}</span>
    </div>
    {prices && <>
      <div className="quote-row"><span>Best bid</span><span>{format(prices.best_bid)}</span></div>
      <div className="quote-row"><span>Best ask</span><span>{format(prices.best_ask)}</span></div>
      <div className="quote-row"><span>Last trade</span><span>{format(prices.last_price)}</span></div>
      <div className="quote-row"><span>Spread</span><span>{format(prices.spread)}</span></div>
      <div className="live-price-actions">
        <button type="button" className="btn btn-small" disabled={disabled || !!error || prices.best_bid === null || prices.best_bid <= 0 || prices.best_bid >= 1}
          onClick={() => prices.best_bid !== null && onSelectPrice(prices.best_bid)}>Use bid</button>
        <button type="button" className="btn btn-small" disabled={disabled || !!error || prices.best_ask === null || prices.best_ask <= 0 || prices.best_ask >= 1}
          onClick={() => prices.best_ask !== null && onSelectPrice(prices.best_ask)}>Use ask</button>
      </div>
      {prices.warnings.map((warning) => <p className="muted" key={warning}>{warning}</p>)}
    </>}
    {error && <p className="inline-error">Live refresh failed. {prices ? "Showing the last successful prices. " : ""}Retrying automatically.</p>}
    {crossing && <p className="quote-slippage-warn">Your limit crosses the current book and may fill immediately; taker fees may apply.</p>}
    <p className="muted live-price-note">Live market WebSocket with automatic REST fallback. Prices older than 15 seconds are marked stale. Your limit changes only when you edit it or choose a price above.</p>
  </div>;
}
