// Backend REST API. Shapes live in ./types, request helpers in ./http, and
// order-submission deduplication in ./submissions.
import { BASE_URL, getJson, sendJson } from "./http";
import { savedSubmissionReferences, sendOrderJson } from "./submissions";
import type {
  Balance, BulkCancellationResult, DiscoveryEvent, DiscoveryPage, EditPendingOrderRequest, ExecutionFill,
  ExecutionReport, ExitPositionRequest, HistoryRange, MarketCategory, MarketPriceHistory, MarketPrices,
  MarketSummary, OpenPositionRequest, OrderResult, OrderRow, PendingOrderRow, Portfolio, Position, Quote,
  ResolvedMarket, RunLogEntry, StrategyConfigEntry, SubmissionStatus, TradingDeskStatus,
} from "./types";

export * from "./types";
export { MARKET_WS_BASE } from "./http";
export { SubmissionPendingError } from "./submissions";

export const api = {
  polymarketHistory: (token: string, range: HistoryRange, signal?: AbortSignal) => getJson<MarketPriceHistory>(`/api/discovery/history/${encodeURIComponent(token)}?time_range=${range}`, signal),
  polymarketEvents: (params: { q: string; category: string; sort: string; page: number }, signal?: AbortSignal) => {
    const query = new URLSearchParams({ q: params.q, category: params.category, sort: params.sort, page: String(params.page), limit: "12" });
    return getJson<DiscoveryPage>(`/api/discovery/events?${query}`, signal);
  },
  polymarketPrices: async (tokens:string[],signal?:AbortSignal) => {
    const response=await fetch(`${BASE_URL}/api/discovery/prices`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({token_ids:tokens}),signal});
    if(!response.ok)throw new Error("Public market prices unavailable");
    return response.json() as Promise<{prices:import("../hooks/discoveryQuotes").DiscoveryQuote[];missing_tokens:string[]}>;
  },
  polymarketEvent: (id: string, signal?: AbortSignal) => getJson<DiscoveryEvent>(`/api/discovery/events/${encodeURIComponent(id)}`, signal),
  toolGet: <T>(path: string, signal?: AbortSignal) => getJson<T>(`/api/tools/${path}`, signal),
  toolSend: <T>(path: string, body: unknown, method = "POST") => sendJson<T>(`/api/tools/${path}`, method, body),
  executions: (offset = 0, signal?: AbortSignal, limit = 50) => getJson<ExecutionReport>(`/api/executions?limit=${limit}&offset=${offset}`, signal),
  executionFills: (orderId: string, signal?: AbortSignal) => getJson<ExecutionFill[]>(`/api/executions/${encodeURIComponent(orderId)}/fills`, signal),
  syncExecutions: () => sendJson<{ status: string }>("/api/executions/sync", "POST", {}),
  savedSubmissionReferences,
  submissions: () => getJson<SubmissionStatus[]>("/api/submissions"),
  submission: (requestId: string) => getJson<SubmissionStatus>(`/api/submissions/${encodeURIComponent(requestId)}`),
  tradingDeskStatus: (signal?: AbortSignal) => getJson<TradingDeskStatus>("/api/trading-desk/status", signal),
  cancelSelectedOrders: (orderIds: number[]) => sendJson<BulkCancellationResult>("/api/pending-orders/cancel-selected", "POST", {
    order_ids: orderIds, confirm: true,
  }),
  cancelMarketOrders: (market: string, assetId?: string) => sendJson<BulkCancellationResult>("/api/pending-orders/cancel-market", "POST", {
    market, asset_id: assetId, confirm: true,
  }),
  marketPrices: (tokenId: string, signal?: AbortSignal) =>
    getJson<MarketPrices>(`/api/markets/${encodeURIComponent(tokenId)}/prices`, signal),
  holdings: (tokenId: string) => getJson<{ total_shares: number; reserved_shares: number; available_shares: number }>(
    `/api/markets/${encodeURIComponent(tokenId)}/holdings`
  ),
  orderRules: (tokenId: string, conditionId?: string | null) =>
    getJson<{ tick_size: string; min_order_size: string | null }>(
      `/api/markets/${encodeURIComponent(tokenId)}/rules${conditionId ? `?condition_id=${encodeURIComponent(conditionId)}` : ""}`
    ),
  trackPendingOrder: (id: number, stopLoss: number, takeProfit: number) =>
    sendJson<PendingOrderRow>(`/api/pending-orders/${id}/track`, "POST", {
      confirm: true, stop_loss: stopLoss, take_profit: takeProfit,
    }),
  positions: (status: "open" | "closed" | "all" = "open") =>
    getJson<Position[]>(`/api/positions?status=${status}`),
  resolvedMarkets: () => getJson<ResolvedMarket[]>("/api/resolved-markets"),
  balance: () => getJson<Balance>("/api/account/balance"),
  strategies: () => getJson<StrategyConfigEntry[]>("/api/strategies"),
  runs: () => getJson<RunLogEntry[]>("/api/runs"),
  liveStatus: () => getJson<{ live_trading: boolean }>("/api/config/live-status"),

  exitPosition: (id: number, body: ExitPositionRequest) =>
    sendOrderJson<OrderResult>(`/api/positions/${id}/exit`, "POST", body),
  adjustRisk: (id: number, body: { stop_loss_enabled?:boolean;take_profit_enabled?:boolean;stop_loss?: number; take_profit?: number; trailing_stop?: number|null }) =>
    sendJson<Position>(`/api/positions/${id}/risk`, "PATCH", body),
  updateStrategyConfig: (key: string, config: Record<string, number | string>) =>
    sendJson<StrategyConfigEntry>(`/api/strategies/${key}/config`, "PUT", { config }),

  browseMarkets: (keyword: string, category?: MarketCategory) => {
    const params = new URLSearchParams();
    if (keyword) params.set("keyword", keyword);
    if (category) params.set("category", category);
    return getJson<MarketSummary[]>(`/api/markets?${params.toString()}`);
  },
  openPosition: (body: OpenPositionRequest) => sendOrderJson<OrderResult>("/api/positions/open", "POST", body),

  orders: () => getJson<OrderRow[]>("/api/orders"),
  portfolio: () => getJson<Portfolio>("/api/portfolio"),

  quote: (tokenId: string, side: "buy" | "sell", amount: number) =>
    getJson<Quote>(`/api/markets/${tokenId}/quote?side=${side}&amount=${amount}`),
  pendingOrders: () => getJson<PendingOrderRow[]>("/api/pending-orders"),
  cancelPendingOrder: (id: number) => sendJson<PendingOrderRow>(`/api/pending-orders/${id}/cancel`, "POST", {}),
  editPendingOrder: (id: number, body: EditPendingOrderRequest) =>
    body.price !== undefined || body.size !== undefined || body.time_in_force !== undefined || body.expiration !== undefined
      ? sendOrderJson<PendingOrderRow>(`/api/pending-orders/${id}`, "PATCH", body)
      : sendJson<PendingOrderRow>(`/api/pending-orders/${id}`, "PATCH", body),
};
