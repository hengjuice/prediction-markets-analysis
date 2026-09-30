import { useEffect, useState } from "react";
import { api, type Quote } from "../api/client";

export function useQuote(tokenId: string, side: "buy" | "sell", amount: number) {
  const [quote, setQuote] = useState<Quote | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!tokenId || !amount || amount <= 0 || Number.isNaN(amount)) {
      setQuote(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .quote(tokenId, side, amount)
      .then((q) => {
        if (!cancelled) {
          setQuote(q);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [tokenId, side, amount]);

  return { quote, loading, error };
}
