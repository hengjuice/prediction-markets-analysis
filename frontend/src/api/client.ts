const BASE_URL = "http://127.0.0.1:8000";

export interface Position {
  id: number;
  token_id: string;
  strategy: string;
  team: string;
  question: string;
  entry_price: number;
  shares: number;
  status: string;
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

export type OrderType = "market" | "limit";

export interface OpenPositionRequest {
  condition_id: string;
  token_id: string;
  question: string;
  outcome: string;
  order_type: OrderType;
  stake?: number;
  shares?: number;
  limit_price?: number;
  stop_loss?: number;
  take_profit?: number;
  confirm: boolean;
}

export interface ExitPositionRequest {
  order_type: OrderType;
  limit_price?: number;
  confirm: boolean;
}

export interface OrderResult {
  pending: boolean;
  id: number;
  status?: string;
  [key: string]: unknown;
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
  id: number;
  clob_order_id: string;
  token_id: string;
  condition_id: string | null;
  side: "buy" | "sell";
  price: number;
  size: number;
  status: string;
  purpose: "open" | "exit";
  question: string;
  outcome: string;
  position_id: number | null;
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
  confirm: boolean;
  price?: number;
  size?: number;
  stop_loss?: number;
  take_profit?: number;
}

export interface OrderRow {
  market: string;
  outcome: string;
  shares: number;
  entry: number;
  exit: number | null;
  close_type: "Stop-loss" | "Take-profit" | "Manual" | "Resolved" | "Exited early";
  result: "WON" | "LOST" | null;
  pnl: number | null;
  pnl_pct: number | null;
  closed_at: string | null;
}

export interface LookbackDelta {
  absolute: number | null;
  pct: number | null;
  available: boolean;
}

export interface Portfolio {
  cash_balance: number | null;
  positions_value: number;
  total_value: number | null;
  as_of: string | null;
  lookbacks: Record<"1h" | "24h" | "7d" | "30d" | "all", LookbackDelta>;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`);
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

export const api = {
  positions: (status: "open" | "closed" | "all" = "open") =>
    getJson<Position[]>(`/api/positions?status=${status}`),
  resolvedMarkets: () => getJson<ResolvedMarket[]>("/api/resolved-markets"),
  balance: () => getJson<Balance>("/api/account/balance"),
  strategies: () => getJson<StrategyConfigEntry[]>("/api/strategies"),
  runs: () => getJson<RunLogEntry[]>("/api/runs"),
  liveStatus: () => getJson<{ live_trading: boolean }>("/api/config/live-status"),

  exitPosition: (id: number, body: ExitPositionRequest) =>
    sendJson<OrderResult>(`/api/positions/${id}/exit`, "POST", body),
  adjustRisk: (id: number, body: { stop_loss?: number; take_profit?: number }) =>
    sendJson<Position>(`/api/positions/${id}/risk`, "PATCH", body),
  updateStrategyConfig: (key: string, config: Record<string, number | string>) =>
    sendJson<StrategyConfigEntry>(`/api/strategies/${key}/config`, "PUT", { config }),

  browseMarkets: (keyword: string, category?: MarketCategory) => {
    const params = new URLSearchParams();
    if (keyword) params.set("keyword", keyword);
    if (category) params.set("category", category);
    return getJson<MarketSummary[]>(`/api/markets?${params.toString()}`);
  },
  openPosition: (body: OpenPositionRequest) => sendJson<OrderResult>("/api/positions/open", "POST", body),

  orders: () => getJson<OrderRow[]>("/api/orders"),
  portfolio: () => getJson<Portfolio>("/api/portfolio"),

  quote: (tokenId: string, side: "buy" | "sell", amount: number) =>
    getJson<Quote>(`/api/markets/${tokenId}/quote?side=${side}&amount=${amount}`),
  pendingOrders: () => getJson<PendingOrderRow[]>("/api/pending-orders"),
  cancelPendingOrder: (id: number) => sendJson<PendingOrderRow>(`/api/pending-orders/${id}/cancel`, "POST", {}),
  editPendingOrder: (id: number, body: EditPendingOrderRequest) =>
    sendJson<PendingOrderRow>(`/api/pending-orders/${id}`, "PATCH", body),
};
