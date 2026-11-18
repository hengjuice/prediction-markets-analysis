import { useEffect, useState } from "react";
import { api } from "../api/client";

export default function LimitOrderRules({ tokenId, conditionId }: { tokenId: string; conditionId?: string | null }) {
  const requestKey = `${tokenId}:${conditionId ?? ""}`;
  const [result, setResult] = useState<{
    key: string; rules?: { tick_size: string; min_order_size: string | null }; error?: string;
  } | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.orderRules(tokenId, conditionId).then((rules) => {
      if (!cancelled) setResult({ key: requestKey, rules });
    }).catch((err) => {
      if (!cancelled) setResult({ key: requestKey, error: err instanceof Error ? err.message : String(err) });
    });
    return () => { cancelled = true; };
  }, [tokenId, conditionId, requestKey]);
  const current = result?.key === requestKey ? result : null;
  if (current?.error) return <p className="inline-error">Trading rules unavailable: {current.error}. The order will be checked again before submission.</p>;
  if (!current?.rules) return <p className="muted">Fetching limit-order rules…</p>;
  return <p className="muted">Price increment: {current.rules.tick_size}
    {current.rules.min_order_size !== null && ` · Minimum size: ${current.rules.min_order_size} shares`}
    . Invalid orders are rejected before submission.</p>;
}
