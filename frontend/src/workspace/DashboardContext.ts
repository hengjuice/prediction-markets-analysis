import { createContext, useContext } from "react";
import type {
  MarketOutcome,
  MarketSummary,
  OrderRow,
  Portfolio,
  RunLogEntry,
  StrategyConfigEntry,
} from "../api/client";
import type { LiveAccount, LivePendingOrder, LivePosition } from "../hooks/usePositionsSocket";

/**
 * Everything a dock panel needs from the dashboard. Dockview renders panels
 * through React portals, so they sit under this provider even when dragged
 * into floating groups.
 */
export interface DashboardState {
  account: LiveAccount | null;
  portfolio: Portfolio | null;
  positions: LivePosition[] | null;
  pendingOrders: LivePendingOrder[] | null;
  orders: OrderRow[] | null;
  strategies: StrategyConfigEntry[] | null;
  runs: RunLogEntry[] | null;
  liveTrading: boolean | null;
  cancellingId: number | null;
  bulkBusy: boolean;
  onAdjustRisk: (id: number, stopLoss: number, takeProfit: number, trailingStop: number | null, stopEnabled: boolean, profitEnabled: boolean) => Promise<void>;
  onExit: (position: LivePosition) => void;
  onEditOrder: (order: LivePendingOrder) => void;
  onTrackOrder: (order: LivePendingOrder) => void;
  onCancelOrder: (id: number) => void;
  onBulkCancel: (mode: "selected" | "market", orders: LivePendingOrder[]) => void;
  onSelectOutcome: (market: MarketSummary, outcome: MarketOutcome) => void;
  onSaveStrategyConfig: (key: string, config: Record<string, number | string>) => Promise<void>;
  onSubmissionsResolved: (ids: string[]) => void;
}

export const DashboardContext = createContext<DashboardState | null>(null);

export function useDashboard(): DashboardState {
  const value = useContext(DashboardContext);
  if (!value) throw new Error("useDashboard must be used inside DashboardContext");
  return value;
}
