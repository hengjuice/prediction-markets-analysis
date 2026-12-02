import type { AddPanelPositionOptions, DockviewApi, IDockviewPanel, SerializedDockview } from "dockview-react";
import { PANELS, panelDefinition, type PanelId } from "./panelRegistry";

const STORAGE_KEY = "trading-console.dock-layout.v1";

export const PRESETS = [
  { id: "trading", label: "Trading", description: "Positions and orders, with account and activity alongside" },
  { id: "markets", label: "Markets", description: "Market discovery with positions and watchlist at hand" },
  { id: "review", label: "Review", description: "Closed positions, executions and performance" },
  { id: "settings", label: "Settings", description: "Trading controls, defaults and run history" },
] as const;

export type PresetId = typeof PRESETS[number]["id"];

function add(api: DockviewApi, id: PanelId, position?: AddPanelPositionOptions, inactive = false) {
  return api.addPanel({ id, component: id, title: panelDefinition(id)!.title, position, inactive });
}

const within = (panel: IDockviewPanel): AddPanelPositionOptions => ({ referencePanel: panel, direction: "within" });
const beside = (panel: IDockviewPanel, direction: "left" | "right" | "above" | "below"): AddPanelPositionOptions => ({ referencePanel: panel, direction });

/** Replace the whole workspace with one of the built-in arrangements. */
export function applyPreset(api: DockviewApi, preset: PresetId) {
  api.clear();
  const width = api.width || window.innerWidth;
  const height = api.height || window.innerHeight;
  // Group sizes are set once every split exists, since each new split re-divides its neighbours.
  const columnWidth = (fraction: number, min: number) => ({ width: Math.max(min, Math.round(width * fraction)) });
  const rowHeight = (fraction: number) => ({ height: Math.round(height * fraction) });
  switch (preset) {
    case "trading": {
      const positions = add(api, "positions");
      add(api, "orders", within(positions), true);
      add(api, "markets", within(positions), true);
      const account = add(api, "account", beside(positions, "left"));
      add(api, "portfolio", beside(account, "below"));
      const history = add(api, "history", { direction: "below" });
      add(api, "executions", within(history), true);
      add(api, "performance", within(history), true);
      add(api, "submissions", within(history), true);
      const watchlist = add(api, "watchlist", beside(history, "right"));
      history.group.api.setSize(rowHeight(0.38));
      account.group.api.setSize(columnWidth(0.24, 280));
      watchlist.group.api.setSize(columnWidth(0.3, 320));
      positions.api.setActive();
      break;
    }
    case "markets": {
      const markets = add(api, "markets");
      const watchlist = add(api, "watchlist", beside(markets, "right"));
      const positions = add(api, "positions", beside(watchlist, "below"));
      add(api, "orders", within(positions), true);
      add(api, "account", within(watchlist), true);
      watchlist.group.api.setSize(columnWidth(0.32, 340));
      markets.api.setActive();
      break;
    }
    case "review": {
      const history = add(api, "history");
      const performance = add(api, "performance", beside(history, "right"));
      add(api, "portfolio", within(performance), true);
      const executions = add(api, "executions", { direction: "below" });
      add(api, "submissions", within(executions), true);
      executions.group.api.setSize(rowHeight(0.4));
      performance.group.api.setSize(columnWidth(0.4, 360));
      history.api.setActive();
      break;
    }
    case "settings": {
      const controls = add(api, "controls");
      const defaults = add(api, "defaults", beside(controls, "right"));
      add(api, "runs", beside(defaults, "below"));
      defaults.group.api.setSize(columnWidth(0.45, 360));
      controls.api.setActive();
      break;
    }
  }
}

/** Focus a panel if it is open; otherwise open it next to the active panel. */
export function showPanel(api: DockviewApi, id: PanelId) {
  const existing = api.getPanel(id);
  if (existing) { existing.api.setActive(); return existing; }
  const anchor = api.activePanel ?? api.panels[0];
  return add(api, id, anchor ? within(anchor) : undefined);
}

export function loadLayout(api: DockviewApi): boolean {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return false;
    const layout = JSON.parse(saved) as SerializedDockview;
    // Ignore a saved layout that names a panel this version no longer has, so it can't break startup.
    const known = new Set<string>(PANELS.map(panel => panel.id));
    if (Object.values(layout.panels ?? {}).some(panel => !known.has(panel.contentComponent ?? ""))) return false;
    api.fromJSON(layout);
    return api.panels.length > 0;
  } catch {
    return false;
  }
}

export function saveLayout(api: DockviewApi) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(api.toJSON())); } catch { /* storage unavailable: layout just won't persist */ }
}
