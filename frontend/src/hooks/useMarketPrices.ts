import { useEffect, useState } from "react";
import { api, MARKET_WS_BASE, type MarketPrices } from "../api/client";

export function useMarketPrices(tokenId: string) {
  const [state, setState] = useState<{ token: string; prices: MarketPrices | null; error: string | null } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!tokenId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    let reconnect: ReturnType<typeof setTimeout>;
    let socket: WebSocket | null = null;
    let lastStream = 0;
    let delay = 1000;
    const controller = new AbortController();
    const ageTimer = setInterval(() => setNow(Date.now()), 1000);
    async function refresh() {
      try {
        if (Date.now() - lastStream > 10000) {
          const prices = await api.marketPrices(tokenId, controller.signal);
          if (!cancelled && Date.now()-lastStream > 10000) setState({ token: tokenId, prices: { ...prices, source: "rest" }, error: null });
        }
      } catch (err) {
        if (!cancelled && Date.now()-lastStream > 10000) setState(previous => ({ token: tokenId,
          prices: previous?.token === tokenId ? previous.prices : null, error: String(err) }));
      } finally { if (!cancelled) timer = setTimeout(refresh, 3000); }
    }
    function connect() {
      if (cancelled) return;
      socket = new WebSocket(`${MARKET_WS_BASE}/ws/market/${encodeURIComponent(tokenId)}`);
      socket.onmessage = event => {
        try {
          const prices: MarketPrices = JSON.parse(event.data);
          if (prices.token_id !== tokenId || !Number.isFinite(Date.parse(prices.fetched_at)) || Math.abs(Date.now()-Date.parse(prices.fetched_at)) > 15000) return;
          lastStream = Date.now(); delay = 1000;
          if (!cancelled) setState({ token: tokenId, prices, error: null });
        } catch { /* Ignore malformed events; polling remains active. */ }
      };
      socket.onerror = () => socket?.close();
      socket.onclose = () => {
        lastStream = 0;
        if (!cancelled) { reconnect = setTimeout(connect, delay + Math.random()*500); delay = Math.min(30000, delay*2); }
      };
    }
    connect(); void refresh();
    return () => { cancelled = true; controller.abort(); clearTimeout(timer); clearTimeout(reconnect); clearInterval(ageTimer); socket?.close(); };
  }, [tokenId]);
  const current = state?.token === tokenId ? state : null;
  const stale = current?.prices && now-Date.parse(current.prices.fetched_at) > 15000;
  return { prices: current?.prices ?? null, error: stale ? "Prices are stale" : current?.error ?? null };
}
