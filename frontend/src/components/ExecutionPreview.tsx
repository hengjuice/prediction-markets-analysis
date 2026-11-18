import { useEffect, useState } from "react";
import { api } from "../api/client";

interface Preview { fetched_at: string; complete: boolean; shares: number; notional: number; average_price: number | null;
  estimated_fee: number | null; total: number | null; slippage_pct: number | null; warnings: string[] }
export default function ExecutionPreview({ token, side, amount }: { token: string; side: "buy" | "sell"; amount: number }) {
  const signature = `${token}|${side}|${amount}`;
  const [state, setState] = useState<{ signature: string; data: Preview | null; error: string | null } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!Number.isFinite(amount) || amount <= 0) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const ageTimer = setInterval(() => setNow(Date.now()), 1000);
    async function refresh() {
      try { const data = await api.toolGet<Preview>(`preview?token_id=${encodeURIComponent(token)}&side=${side}&amount=${amount}`, controller.signal);
        if (!controller.signal.aborted) setState({ signature, data, error: null }); }
      catch { if (!controller.signal.aborted) setState(previous => ({ signature, data: previous?.signature === signature ? previous.data : null, error: "Preview unavailable. A market order may be rejected by the fresh execution check." })); }
      finally { if (!controller.signal.aborted) timer = setTimeout(refresh, 5000); }
    }
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); clearInterval(ageTimer); };
  }, [token, side, amount, signature]);
  const current = state?.signature === signature ? state : null;
  const p = current?.data;
  const money = (v: number | null) => v == null ? "Unavailable" : `$${v.toFixed(4)}`;
  if (!Number.isFinite(amount) || amount <= 0) return null;
  return <div className="quote-panel"><strong>Depth and fee preview</strong>
    {current?.error && <p className="inline-error">{current.error}</p>}
    {!p ? <p className="muted">Loading current liquidity and fees…</p> : <>
      <p>{p.complete ? "Displayed depth covers this amount" : "Insufficient displayed depth"} · {p.shares.toFixed(6)} shares · Average {p.average_price?.toFixed(4) ?? "Unavailable"}</p>
      <p>Estimated taker fee: {money(p.estimated_fee)} · {side === "buy" ? "Estimated total debit" : "Estimated net proceeds"}: {money(p.total)}</p>
      <p className="muted">{Math.max(0,Math.floor((now-Date.parse(p.fetched_at))/1000))}s old · Slippage {p.slippage_pct == null ? "unavailable" : `${(p.slippage_pct*100).toFixed(2)}%`}</p>
      {now-Date.parse(p.fetched_at) > 15000 && <p className="inline-error">Preview is stale.</p>}
      {p.warnings.map(w => <p className="inline-error" key={w}>{w}</p>)}
    </>}
  </div>;
}


interface LimitCost { notional: number; estimated_taker_fee: number | null; total_if_taker: number | null }
export function LimitCostPreview({ token, side, price, shares }: { token: string; side: "buy" | "sell"; price: number; shares: number }) {
  const signature = `${token}|${side}|${price}|${shares}`;
  const [state, setState] = useState<{ signature: string; data: LimitCost } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!(price > 0 && price < 1 && shares > 0)) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function run() {
      try {
        const data = await api.toolGet<LimitCost>(`limit-cost?token_id=${encodeURIComponent(token)}&side=${side}&price=${price}&shares=${shares}`, controller.signal);
        if (!controller.signal.aborted) { setState({ signature, data }); setError(null); }
      } catch { if (!controller.signal.aborted) setError("Limit fee preview unavailable"); }
      finally { if (!controller.signal.aborted) timer = setTimeout(run, 15000); }
    }
    void run();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [token, side, price, shares, signature]);
  const data = state?.signature === signature ? state.data : null;
  return <div className="quote-panel"><strong>Limit cost scenario</strong>
    {error && <p className="inline-error">{error}</p>}
    {data && !error ? <><p>Notional at limit: ${data.notional.toFixed(4)} · Estimated taker fee: {data.estimated_taker_fee == null ? "Unavailable" : `$${data.estimated_taker_fee.toFixed(4)}`}</p>
      <p>{side === "buy" ? "Debit" : "Proceeds"} if filled at limit as taker: {data.total_if_taker == null ? "Unavailable" : `$${data.total_if_taker.toFixed(4)}`}</p></> : <p className="muted">Loading fee scenario…</p>}
    <p className="muted">Resting maker fills have zero taker fees. Price improvement, crossing, and future fee changes can alter actual shares and fees.</p>
  </div>;
}
