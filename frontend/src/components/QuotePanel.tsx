import type { Quote } from "../api/client";
import "./QuotePanel.css";

interface QuotePanelProps {
  quote: Quote | null;
  loading: boolean;
  error: string | null;
  side: "buy" | "sell";
}

export default function QuotePanel({ quote, loading, error }: QuotePanelProps) {
  if (loading && !quote) return <p className="muted quote-panel">Fetching live price…</p>;
  if (error) return <p className="inline-error quote-panel">Could not fetch a live quote: {error}</p>;
  if (!quote) return null;

  const slippageKnown = quote.slippage_pct !== null;
  const slippagePct = quote.slippage_pct !== null ? quote.slippage_pct * 100 : null;

  return (
    <div className="quote-panel">
      <div className="quote-row">
        <span>Best bid</span>
        <span>{quote.best_bid !== null ? quote.best_bid.toFixed(4) : "--"}</span>
      </div>
      <div className="quote-row">
        <span>Best ask</span>
        <span>{quote.best_ask !== null ? quote.best_ask.toFixed(4) : "--"}</span>
      </div>
      <div className="quote-row">
        <span>Last trade</span>
        <span>{quote.last_price !== null ? quote.last_price.toFixed(4) : "--"}</span>
      </div>
      <div className="quote-row quote-row-highlight">
        <span>Est. market fill</span>
        <span>{quote.estimated_price !== null ? quote.estimated_price.toFixed(4) : "unavailable"}</span>
      </div>
      {slippageKnown && (
        <div className={`quote-row ${Math.abs(slippagePct!) > 1 ? "quote-slippage-warn" : ""}`}>
          <span>Slippage vs. best price</span>
          <span>{slippagePct!.toFixed(2)}%</span>
        </div>
      )}
      {quote.estimated_fill_error && (
        <p className="inline-error" style={{ marginTop: "0.4rem" }}>
          Market order may not fill: {quote.estimated_fill_error}
        </p>
      )}
    </div>
  );
}
