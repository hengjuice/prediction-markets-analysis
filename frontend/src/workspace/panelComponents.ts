import type { FunctionComponent } from "react";
import type { IDockviewPanelProps } from "dockview-react";
import * as Panels from "./panels";
import type { PanelId } from "./panelRegistry";

/** Dockview component name (the panel id) → React component. */
export const PANEL_COMPONENTS: Record<PanelId, FunctionComponent<IDockviewPanelProps>> = {
  account: Panels.AccountPanel,
  portfolio: Panels.PortfolioPanel,
  positions: Panels.PositionsPanel,
  orders: Panels.OrdersPanel,
  markets: Panels.MarketsPanel,
  watchlist: Panels.WatchlistPanel,
  history: Panels.HistoryPanel,
  executions: Panels.ExecutionsPanel,
  performance: Panels.PerformancePanel,
  submissions: Panels.SubmissionsPanel,
  controls: Panels.ControlsPanel,
  defaults: Panels.DefaultsPanel,
  runs: Panels.RunsPanel,
};
