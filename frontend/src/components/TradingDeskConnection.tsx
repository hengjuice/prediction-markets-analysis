import { useEffect, useState } from "react";
import { api, type TradingDeskStatus } from "../api/client";

export default function TradingDeskConnection() {
  const [status, setStatus] = useState<TradingDeskStatus | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    async function refresh() {
      try {
        const result = await api.tradingDeskStatus(controller.signal);
        if (!cancelled) { setStatus(result); setFailed(false); }
      } catch {
        if (!cancelled) setFailed(true);
      } finally {
        if (!cancelled) timer = setTimeout(refresh, 10_000);
      }
    }
    void refresh();
    return () => { cancelled = true; controller.abort(); if (timer !== undefined) clearTimeout(timer); };
  }, []);
  const label = failed ? "Status unavailable" : !status ? "Checking…"
    : status.status === "online" ? "Online" : status.status === "degraded" ? "Degraded" : "Unavailable";
  const title = `Public Trading Desk health check; does not verify your trading credentials.${status ? ` Last checked: ${new Date(status.checked_at).toLocaleTimeString()}.` : ""}`;
  return <div className="trading-desk-connection" title={title} role="status">
    <span className={`status-dot ${!failed && status?.status === "online" ? "on" : ""}`} />
    <span>Trading Desk: {label}{!failed && status && ` · ${status.latency_ms} ms`}</span>
  </div>;
}
