export type PanelId =
  | "account" | "portfolio" | "positions" | "orders" | "markets"
  | "history" | "executions" | "performance" | "submissions"
  | "watchlist" | "controls" | "defaults" | "runs";

export interface PanelDefinition {
  id: PanelId;
  title: string;
  group: "Portfolio" | "Trading" | "Activity" | "Settings";
  description: string;
}

export const PANELS: PanelDefinition[] = [
  { id: "account", title: "Account", group: "Portfolio", description: "Cash, equity and exposure" },
  { id: "portfolio", title: "Portfolio", group: "Portfolio", description: "Value and performance over time" },
  { id: "positions", title: "Positions", group: "Trading", description: "Open positions and protection" },
  { id: "orders", title: "Open orders", group: "Trading", description: "Pending limit orders" },
  { id: "markets", title: "Markets", group: "Trading", description: "Polymarket discovery and order tickets" },
  { id: "watchlist", title: "Watchlist", group: "Trading", description: "Watched outcomes and alerts" },
  { id: "history", title: "Closed positions", group: "Activity", description: "Completed positions and PnL" },
  { id: "executions", title: "Executions", group: "Activity", description: "Confirmed fills" },
  { id: "performance", title: "Performance", group: "Activity", description: "Realized PnL, fees and funding" },
  { id: "submissions", title: "Submissions", group: "Activity", description: "Order submission status" },
  { id: "controls", title: "Trading controls", group: "Settings", description: "Risk limits and system status" },
  { id: "defaults", title: "Trading defaults", group: "Settings", description: "Default stake and protection" },
  { id: "runs", title: "Run history", group: "Settings", description: "Background run log" },
];

export const panelDefinition = (id: string) => PANELS.find(panel => panel.id === id);
