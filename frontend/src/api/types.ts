// Response and request shapes for the backend REST API.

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
