import { useEffect, useState, type ReactNode } from "react";
import type { DockviewPanelApi, IDockviewPanelProps } from "dockview-react";
import PositionsTable from "../components/PositionsTable";
import PendingOrdersTable from "../components/PendingOrdersTable";
import OrderHistoryTable from "../components/OrderHistoryTable";
import MarketBrowser from "../components/MarketBrowser";
import SubmissionStatusPanel from "../components/SubmissionStatusPanel";
import ExecutionHistory from "../components/ExecutionHistory";
import TradingTools from "../components/TradingTools";
import TradingDefaultsEditor from "../components/TradingDefaultsEditor";
import RunHistory from "../components/RunHistory";
import { AccountCard, PortfolioCard } from "../components/AccountSummary";
import { useDashboard } from "./DashboardContext";

/** Keeps the tab title in sync with a live count, e.g. "Positions · 3". */
function useCountTitle(api: DockviewPanelApi, base: string, count: number | null | undefined) {
  useEffect(() => { api.setTitle(count ? `${base} · ${count}` : base); }, [api, base, count]);
}

/** Whether the panel is the visible tab of its group (hidden tabs pause live feeds). */
function usePanelVisible(api: DockviewPanelApi) {
  const [visible, setVisible] = useState(api.isVisible);
  useEffect(() => {
    const subscription = api.onDidVisibilityChange(event => setVisible(event.isVisible));
    return () => subscription.dispose();
  }, [api]);
  return visible;
}

function Panel({ children, help }: { children: ReactNode; help?: ReactNode }) {
  return <div className="dock-panel">{help}{children}</div>;
}

function Loading({ text = "Loading…" }: { text?: string }) {
  return <p className="muted">{text}</p>;
}

export function AccountPanel() {
  const { account } = useDashboard();
  return <Panel><AccountCard account={account} /></Panel>;
}

export function PortfolioPanel() {
  const { portfolio } = useDashboard();
  return <Panel><PortfolioCard portfolio={portfolio} /></Panel>;
}

export function PositionsPanel({ api }: IDockviewPanelProps) {
  const { positions, onAdjustRisk, onExit } = useDashboard();
  useCountTitle(api, "Positions", positions?.length);
  return <Panel>
    {positions === null ? <Loading text="Connecting…" />
      : positions.length === 0 ? <p className="muted">No open positions.</p>
        : <PositionsTable positions={positions} onAdjustRisk={onAdjustRisk} onExit={onExit} />}
  </Panel>;
}

export function OrdersPanel({ api }: IDockviewPanelProps) {
  const { pendingOrders, onEditOrder, onTrackOrder, onCancelOrder, cancellingId, liveTrading, bulkBusy, onBulkCancel } = useDashboard();
  useCountTitle(api, "Open orders", pendingOrders?.length);
  return <Panel help={<details className="help-disclosure"><summary>About tracked and unmanaged orders</summary>
    <p>Orders found on the exchange remain unmanaged until you choose Track. They can still fill when live trading is disabled.</p></details>}>
    {pendingOrders === null ? <Loading text="Connecting…" />
      : pendingOrders.length === 0 ? <p className="muted">No pending limit orders.</p>
        : <PendingOrdersTable
          orders={pendingOrders}
          onEdit={onEditOrder}
          onTrack={onTrackOrder}
          onCancel={onCancelOrder}
          cancellingId={cancellingId}
          canCancel={liveTrading === true}
          bulkBusy={bulkBusy}
          onCancelSelected={orders => onBulkCancel("selected", orders)}
          onCancelMarket={() => onBulkCancel("market", pendingOrders)}
        />}
  </Panel>;
}

export function MarketsPanel({ api }: IDockviewPanelProps) {
  const { onSelectOutcome } = useDashboard();
  const visible = usePanelVisible(api);
  return <Panel><MarketBrowser active={visible} onSelectOutcome={onSelectOutcome} /></Panel>;
}

export function HistoryPanel({ api }: IDockviewPanelProps) {
  const { orders } = useDashboard();
  useCountTitle(api, "Closed positions", orders?.length);
  return <Panel help={<details className="help-disclosure"><summary>How profit and fees are calculated</summary>
    <p>Confirmed fills with average entry/exit prices. Net PnL subtracts recorded trading fees; unavailable fees or incomplete cost basis leave net PnL blank. Resolved holdings show settlement entitlement, not proof of redemption. Deposits, transfers, and redemption costs are excluded.</p></details>}>
    {orders === null ? <Loading /> : orders.length === 0 ? <p className="muted">No closed positions yet.</p> : <OrderHistoryTable orders={orders} />}
  </Panel>;
}

export function SubmissionsPanel() {
  const { onSubmissionsResolved } = useDashboard();
  return <Panel>
    <SubmissionStatusPanel onResolved={onSubmissionsResolved} />
    <p className="muted">Submissions that still need attention also appear in the strip above the workspace, whichever panels are open.</p>
  </Panel>;
}

export function DefaultsPanel() {
  const { strategies, onSaveStrategyConfig } = useDashboard();
  return <Panel>
    {strategies === null ? <Loading /> : strategies.map(strategy =>
      <TradingDefaultsEditor key={`${strategy.strategy_key}:${strategy.updated_at}`} entry={strategy}
        onSave={config => onSaveStrategyConfig(strategy.strategy_key, config)} />)}
  </Panel>;
}

export function RunsPanel() {
  const { runs } = useDashboard();
  return <Panel><RunHistory runs={runs} /></Panel>;
}

export function WatchlistPanel() { return <Panel><TradingTools section="watchlist" /></Panel>; }
export function ExecutionsPanel() { return <Panel><ExecutionHistory /></Panel>; }
export function PerformancePanel() { return <Panel><TradingTools section="performance" /></Panel>; }
export function ControlsPanel() { return <Panel><TradingTools section="settings" /></Panel>; }

