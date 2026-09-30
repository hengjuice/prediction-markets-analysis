import { useEffect, useState } from "react";
import { api, type MarketCategory, type MarketOutcome, type MarketSummary } from "../api/client";
import "../pages/Dashboard.css";
import "./MarketBrowser.css";

const CATEGORIES: MarketCategory[] = ["Politics", "Sports", "Crypto", "Business", "Science", "Culture", "World", "Other"];

function formatCompactUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  return `$${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value)}`;
}

interface MarketBrowserProps {
  onSelectOutcome: (market: MarketSummary, outcome: MarketOutcome) => void;
}

export default function MarketBrowser({ onSelectOutcome }: MarketBrowserProps) {
  const [keyword, setKeyword] = useState("");
  const [category, setCategory] = useState<MarketCategory | null>(null);
  const [markets, setMarkets] = useState<MarketSummary[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function search(term: string, cat: MarketCategory | null) {
    setLoading(true);
    setError(null);
    try {
      setMarkets(await api.browseMarkets(term, cat ?? undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    search("", null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function selectCategory(next: MarketCategory | null) {
    setCategory(next);
    search(keyword, next);
  }

  return (
    <div>
      <div className="category-tabs">
        <button className={`category-tab ${category === null ? "active" : ""}`} onClick={() => selectCategory(null)}>
          All
        </button>
        {CATEGORIES.map((cat) => (
          <button key={cat} className={`category-tab ${category === cat ? "active" : ""}`} onClick={() => selectCategory(cat)}>
            {cat}
          </button>
        ))}
      </div>

      <form
        className="market-search"
        onSubmit={(e) => {
          e.preventDefault();
          search(keyword, category);
        }}
      >
        <input
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="Search by team, league, or question text (e.g. Roma, Fed)…"
        />
        <button className="btn btn-primary btn-small" type="submit" disabled={loading}>
          {loading ? "Searching…" : "Search"}
        </button>
      </form>
      <p className="muted" style={{ marginBottom: "0.75rem" }}>
        Categories are inferred from each market's question and league — a best-effort browsing aid, not an exact
        classification. Combine a category with a search term to narrow further. The API returns at most 100
        markets per browse with no further pages, so a category or search term is the only way to reach a
        market that isn't in that first batch.
      </p>

      {error && <div className="banner error">{error}</div>}

      {markets === null ? (
        <p className="muted">Loading…</p>
      ) : markets.length === 0 ? (
        <p className="muted">No active markets matched.</p>
      ) : (
        <div className="market-list">
          {markets.map((market) => (
            <div className="market-row" key={market.condition_id}>
              {market.image && <img src={market.image} alt="" className="market-icon" />}
              <div className="market-info">
                <div className="market-question">{market.question}</div>
                <div className="market-meta muted">
                  {market.category && <span className="category-chip">{market.category}</span>} Vol{" "}
                  {formatCompactUsd(market.volume)} · Liq {formatCompactUsd(market.liquidity)}
                  {market.end_date ? ` · ends ${market.end_date}` : ""}
                </div>
              </div>
              <div className="market-outcomes">
                {market.outcomes.map((outcome) => (
                  <button
                    key={outcome.token_id}
                    className="outcome-pill"
                    onClick={() => onSelectOutcome(market, outcome)}
                    disabled={outcome.price === null}
                  >
                    {outcome.outcome} {outcome.price !== null ? outcome.price.toFixed(3) : "--"}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
