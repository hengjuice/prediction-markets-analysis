import { useEffect, useState } from "react";
import { api, type Quote } from "../api/client";

interface QuoteState {
  key: string | null; // request the latest response belongs to
  quote: Quote | null;
  error: string | null;
}

export function useQuote(tokenId: string, side: "buy" | "sell", amount: number) {
  const valid = !!tokenId && !!amount && amount > 0 && !Number.isNaN(amount);
  const key = valid ? `${tokenId}|${side}|${amount}` : null;
  const [state, setState] = useState<QuoteState>({ key: null, quote: null, error: null });

  useEffect(() => {
    if (!valid || key === null) return;
    let cancelled = false;
    api
      .quote(tokenId, side, amount)
      .then((quote) => {
        if (!cancelled) setState({ key, quote, error: null });
      })
      .catch((err) => {
        if (!cancelled) {
          setState((prev) => ({ ...prev, key, error: err instanceof Error ? err.message : String(err) }));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [valid, key, tokenId, side, amount]);

  // The previous quote stays visible while a new one loads; an invalid
  // request shows nothing.
  return {
    quote: valid ? state.quote : null,
    loading: valid && state.key !== key,
    error: state.error,
  };
}
