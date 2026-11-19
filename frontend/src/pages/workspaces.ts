export const WORKSPACES = [
  { id: "overview", label: "Overview", icon: "◫", title: "Your portfolio", description: "Balances, active positions, and orders in one place." },
  { id: "markets", label: "Markets", icon: "⌕", title: "Find your next market", description: "Explore outcomes, compare prices, and open an order ticket." },
  { id: "activity", label: "Activity", icon: "≋", title: "Trading activity", description: "Review completed positions, confirmed fills, and account performance." },
  { id: "watchlist", label: "Watchlist", icon: "☆", title: "Watchlist & alerts", description: "Follow the outcomes you care about and set price or liquidity alerts." },
  { id: "settings", label: "Settings", icon: "⚙", title: "Controls & settings", description: "Manage trading limits, strategy settings, and system health." },
] as const;

export type Workspace = typeof WORKSPACES[number]["id"];

export function currentWorkspace(): Workspace {
  const id = window.location.hash.slice(1);
  return WORKSPACES.find(item => item.id === id)?.id ?? "overview";
}
