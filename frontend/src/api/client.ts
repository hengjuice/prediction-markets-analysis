const BASE_URL = typeof window !== "undefined" ? `${window.location.protocol}//${window.location.hostname}:8000` : "http://192.168.1.2:8000";
export const MARKET_WS_BASE = BASE_URL.replace(/^http/, "ws");

export interface Position {
  id: number;
  token_id: string;
  strategy: string;
  team: string;
  question: string;
  entry_price: number;
  entry_price_source?: string;
  entry_fee_basis?: number | null;
  shares: number;
  status: string;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss: number;
  take_profit: number;
  opened_at: string | null;
  updated_at: string | null;
  closed_at: string | null;
  closed_reason: string | null;
}

export interface ResolvedMarket {
  market: string;
  outcome: string;
  shares: string;
  entry: string;
  result: string;
  pnl: string;
}

export interface Balance {
  balance: number | null;
  allowances_enabled: number | null;
  allowances_total: number | null;
  available: boolean;
}

export interface StrategyConfigEntry {
  strategy_key: string;
  config: Record<string, number | string>;
  updated_at: string | null;
}

export interface RunLogEntry {
  id: number;
  strategy_key: string;
  action: string;
  payload: Record<string, unknown>;
  result: Record<string, unknown>;
  live: boolean;
  created_at: string;
}

export interface MarketOutcome {
  price_source?:string;price_basis?:string;price_updated_at?:string;
  token_id: string;
  outcome: string;
  price: number | null;
  condition_id: string;
  question: string;
}

export type MarketCategory = "Politics" | "Sports" | "Crypto" | "Business" | "Science" | "Culture" | "World" | "Other";

export interface MarketSummary {
  condition_id: string;
  question: string;
  outcomes: MarketOutcome[];
  category?: MarketCategory;
  image?: string | null;
  icon?: string | null;
  slug?: string | null;
  volume?: number | null;
  liquidity?: number | null;
  volume_24hr?: number | null;
  best_bid?: number | null;
  best_ask?: number | null;
  spread?: number | null;
  end_date?: string | null;
  game_start_time?: string | null;
}

export interface DiscoveryMarket extends MarketSummary {
  id: string; label: string; description: string; tradable: boolean; trade_warning: string | null;
}
export interface DiscoveryEvent {
  id: string; title: string; slug: string | null; image: string | null; description: string;
  resolution_source: string; volume: number | null; volume_24hr: number | null; liquidity: number | null;
  end_date: string | null; live: boolean; markets: DiscoveryMarket[]; market_count: number;
  tags: { slug: string; label: string }[];
}
export type HistoryRange = "1h" | "6h" | "1d" | "1w" | "1m" | "max";
export interface MarketPriceHistory {
  token_id: string; time_range: HistoryRange; history: { t: number; p: number }[];
  start: number; end: number; resolution_minutes: number; skipped_count: number;
  source: string; fetched_at: string;
}
export interface DiscoveryPage {
  events: DiscoveryEvent[]; page: number; limit: number; has_more: boolean; source: string;
  fetched_at: string; sort: string; categories: { slug: string; label: string }[];
}

export type OrderType = "market" | "limit";

export interface OpenPositionRequest {
  trailing_stop?:number; time_in_force?:"GTC"|"GTD"; expiration?:number;
  max_slippage?: number;
  side?: "buy" | "sell";
  condition_id: string;
  token_id: string;
  question: string;
  outcome: string;
  order_type: OrderType;
  stake?: number;
  shares?: number;
  limit_price?: number;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss?: number;
  take_profit?: number;
  confirm: boolean;
}

export interface ExitPositionRequest {
  time_in_force?:"GTC"|"GTD"; expiration?:number;
  max_slippage?: number;
  order_type: OrderType;
  limit_price?: number;
  confirm: boolean;
}

export interface SubmissionStatus {
  stage?:string;
  request_id: string; operation: string;
  status: "CHECKING" | "SUBMITTING" | "ACCEPTED" | "UNCERTAIN" | "COMPLETED" | "REJECTED";
  message: string; error: string | null; exchange_order_id: string | null;
  question: string | null; side: string | null; created_at: string; updated_at: string;
  exchange_status?: string;
}

export class SubmissionPendingError extends Error {
  requestId: string;
  constructor(requestId: string) {
    super(`Checking order status (reference ${requestId}). The outcome is not confirmed; this retry has not sent another exchange order. Close this ticket to view Order submissions.`);
    this.requestId = requestId;
  }
}

export interface OrderResult {
  pending: boolean;
  id: number;
  status?: string;
  [key: string]: unknown;
}

export interface BulkCancellationResult {
  results: { id: number | null; clob_order_id: string | null; question: string; outcome: string;
    side: string; status: "cancelled" | "filled" | "not_cancelled" | "unconfirmed" | "not_found";
    message: string; filled_size: number; additional_filled_size: number }[];
  counts: Record<"cancelled" | "filled" | "not_cancelled" | "unconfirmed" | "not_found", number>;
  warning: string | null;
}

export interface TradingDeskStatus {
  status: "online" | "degraded" | "offline";
  latency_ms: number;
  checked_at: string;
}

export interface MarketPrices {
  source?: "websocket" | "rest";
  token_id: string;
  best_bid: number | null;
  best_ask: number | null;
  last_price: number | null;
  spread: number | null;
  fetched_at: string;
  warnings: string[];
}

export interface Quote {
  token_id: string;
  side: "buy" | "sell";
  amount: number;
  best_bid: number | null;
  best_ask: number | null;
  last_price: number | null;
  estimated_price: number | null;
  estimated_fill_error: string | null;
  slippage_pct: number | null;
}

export interface PendingOrderRow {
  trailing_stop?:number|null; time_in_force?:"GTC"|"GTD"; expiration?:number|null;
  id: number;
  clob_order_id: string;
  token_id: string;
  condition_id: string | null;
  side: "buy" | "sell";
  price: number;
  size: number;
  status: string;
  filled_size?: number;
  confirmed_size?: number;
  average_fill_price?: number | null;
  confirmed_fees?: number | null;
  purpose: "open" | "exit" | "unmanaged";
  question: string;
  outcome: string;
  position_id: number | null;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss?: number | null;
  take_profit?: number | null;
  created_at: string | null;
  current_price?: number | null;
  image?: string | null;
  icon?: string | null;
  slug?: string | null;
  volume?: number | null;
  liquidity?: number | null;
  volume_24hr?: number | null;
  best_bid?: number | null;
  best_ask?: number | null;
  spread?: number | null;
  one_hour_price_change?: number | null;
  one_day_price_change?: number | null;
  one_week_price_change?: number | null;
  one_month_price_change?: number | null;
  one_year_price_change?: number | null;
  start_date?: string | null;
  end_date?: string | null;
  game_start_time?: string | null;
}

export interface EditPendingOrderRequest {
  trailing_stop?:number|null; time_in_force?:"GTC"|"GTD"; expiration?:number;
  confirm: boolean;
  price?: number;
  size?: number;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss?: number;
  take_profit?: number;
}

export interface ExecutionFill {
  fill_key: string; trade_id: string; side: string; shares: number; price: number;
  fee: number | null; fee_source: string | null; role: string; matched_at: string;
}

export interface ExecutionOrder {
  order_id: string; token_id: string; side: string; market: string; outcome: string | null;
  shares: number; average_price: number; notional: number; fees: number | null;
  net_cash: number | null; fill_count: number; first_fill_at: string; last_fill_at: string;
  reference_price: number | null; reference_type: string | null; slippage_pct: number | null;
}

export interface ExecutionReport {
  orders: ExecutionOrder[]; total_orders: number; total_fills: number; limit: number; offset: number;
  sync: { status: "WAITING" | "SCANNING" | "IDLE" | "ERROR"; history_complete: boolean;
    last_complete_at: string | null; error: string | null; skipped_count: number; page_count: number };
}

export interface OrderRow {
  gross_pnl: number | null;
  fees: number | null;
  basis_complete: boolean;
  time_order_ambiguous: boolean;
  settlement_value: number | null;
  price_source: string;
  market: string;
  outcome: string;
  shares: number;
  entry: number;
  exit: number | null;
  close_type: string;
  result: "WON" | "LOST" | null;
  pnl: number | null;
  pnl_pct: number | null;
  closed_at: string | null;
}

export interface LookbackDelta {
  absolute: number | null;
  pct: number | null;
  available: boolean;
  partial?: boolean;
  baseline_as_of?: string | null;
}

export interface Portfolio {
  cash_balance: number | null;
  positions_value: number;
  total_value: number | null;
  as_of: string | null;
  lookbacks: Record<"1h" | "24h" | "7d" | "30d" | "all", LookbackDelta>;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, { signal });
  if (!response.ok) {
    throw new Error(`${path} failed: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

async function sendJson<T>(path: string, method: string, body: unknown): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail ?? `${path} failed: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

const SUBMISSION_STORAGE = "trading-console-submissions-v1";
type StoredSubmissions = Record<string, { requestId: string; createdAt: string }>;

function storedSubmissions(): StoredSubmissions {
  const raw = localStorage.getItem(SUBMISSION_STORAGE);
  if (!raw) return {};
  const parsed = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Invalid saved submission references");
  return parsed as StoredSubmissions;
}

function saveSubmission(key: string, entry: StoredSubmissions[string] | null) {
  const values = storedSubmissions();
  if (entry) values[key] = entry; else delete values[key];
  localStorage.setItem(SUBMISSION_STORAGE, JSON.stringify(values));
}

function newSubmissionId(): string {
  // randomUUID is restricted to secure contexts; LAN HTTP still supports
  // cryptographically secure getRandomValues.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((value) => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

async function sendOrderJson<T>(path: string, method: string, body: object): Promise<T> {
  const signature = JSON.stringify([BASE_URL, method, path, body]);
  let entry: StoredSubmissions[string] | undefined;
  try {
    entry = storedSubmissions()[signature];
  } catch {
    throw new Error("Cannot read saved submission references. No order was sent; restore browser storage before submitting.");
  }
  if (entry) {
    try {
      const saved = await getJson<SubmissionStatus>(`/api/submissions/${encodeURIComponent(entry.requestId)}`);
      if (saved.status === "REJECTED") entry = undefined;
      else if (saved.status !== "COMPLETED") throw new SubmissionPendingError(entry.requestId);
    } catch (error) {
      if (error instanceof SubmissionPendingError) throw error;
      // If lookup fails, retry only the same backend identity. Its durable
      // guard either returns the saved result or leaves the outcome uncertain.
    }
  }
  if (!entry) {
    try {
      entry = { requestId: newSubmissionId(), createdAt: new Date().toISOString() };
      saveSubmission(signature, entry);
    } catch {
      throw new Error("Cannot save the submission reference. No order was sent; enable browser storage first.");
    }
  }
  let response: Response;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30_000);
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, request_id: entry.requestId }), signal: controller.signal,
    });
  } catch {
    throw new SubmissionPendingError(entry.requestId);
  } finally { clearTimeout(timeout); }
  if (response.status >= 500) throw new SubmissionPendingError(entry.requestId);
  const result = await response.json().catch(() => null);
  if (!result) throw new SubmissionPendingError(entry.requestId);
  if (response.status === 202 || result.submission_status === "CHECKING") throw new SubmissionPendingError(entry.requestId);
  if (!response.ok) {
    // Validation/permission failures cannot place an order; retain conflicts
    // because that identity may refer to an earlier unresolved request.
    if ([400, 401, 403, 404, 422].includes(response.status)) {
      try { saveSubmission(signature, null); } catch { /* Keep the safe original identity if storage is unavailable. */ }
    }
    throw new Error(result.detail ?? `Submission failed: ${response.status}`);
  }
  try { saveSubmission(signature, null); } catch { /* Reusing a completed identity is safe. */ }
  return result as T;
}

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
  savedSubmissionReferences: (): SubmissionStatus[] => {
    try {
      return Object.entries(storedSubmissions()).flatMap(([signature, entry]) => {
        const [baseUrl, , path, body] = JSON.parse(signature);
        if (baseUrl !== BASE_URL || !entry.requestId) return [];
        return [{ request_id: entry.requestId, operation: path, status: "CHECKING" as const,
          message: "No server confirmation is available yet. This saved reference will be reused if you retry the same action.",
          error: null, exchange_order_id: null, question: body?.question ?? null, side: body?.side ?? null,
          created_at: entry.createdAt, updated_at: entry.createdAt }];
      });
    } catch { return []; }
  },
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
