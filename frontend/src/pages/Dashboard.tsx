import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  SubmissionPendingError,
  type BulkCancellationResult,
  type MarketOutcome,
  type MarketSummary,
  type OrderRow,
  type OrderType,
  type Portfolio,
  type RunLogEntry,
  type StrategyConfigEntry,
} from "../api/client";
import { usePositionsSocket, type LivePendingOrder, type LivePosition } from "../hooks/usePositionsSocket";
import { useToasts } from "../hooks/useToasts";
import PositionsTable from "../components/PositionsTable";
import PendingOrdersTable from "../components/PendingOrdersTable";
import OrderHistoryTable from "../components/OrderHistoryTable";
import MarketBrowser from "../components/MarketBrowser";
import OpenPositionModal from "../components/OpenPositionModal";
import ExitModal from "../components/ExitModal";
import type { Duration } from "../components/orderDurationRules";
import type { EditTerms } from "../components/EditOrderModal";
import EditOrderModal from "../components/EditOrderModal";
import ToastStack from "../components/ToastStack";
import TrackOrderModal from "../components/TrackOrderModal";
import BulkCancelModal, { type BulkCancelRequest } from "../components/BulkCancelModal";
import TradingDeskConnection from "../components/TradingDeskConnection";
import SubmissionStatusPanel from "../components/SubmissionStatusPanel";
import ExecutionHistory from "../components/ExecutionHistory";
import TradingTools from "../components/TradingTools";
import "./Dashboard.css";
import "./Workspace.css";

const POLL_INTERVAL_MS = 30_000;

function StrategyConfigEditor({
  entry,
  onSave,
}: {
  entry: StrategyConfigEntry;
  onSave: (config: Record<string, number | string>) => Promise<void>;
}) {
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(entry.config).map(([k, v]) => [k, String(v)]))
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setValues(Object.fromEntries(Object.entries(entry.config).map(([k, v]) => [k, String(v)])));
  }, [entry.config]);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      const parsed = Object.fromEntries(
        Object.entries(values).map(([k, v]) => [k, Number.isNaN(Number(v)) ? v : Number(v)])
      );
      await onSave(parsed);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="strategy-card">
      <div className="strategy-card-title">{entry.strategy_key === "sports_scanner" ? "Sports scanner" : "Managed team positions"}</div>
      <div className="field-grid">
        {Object.entries(values).map(([key, value]) => (
          <label key={key}>
            {({ keyword: "Search term", max_bet: "Maximum bet ($)", bankroll_fraction: "Bankroll fraction", min_edge: "Minimum edge", kelly_fraction: "Kelly fraction", stake: "Entry amount ($)", max_total: "Maximum total allocation ($)", stop_loss: "Stop-loss fraction", take_profit: "Take-profit fraction", poll_seconds: "Refresh interval (seconds)" } as Record<string, string>)[key] ?? key}
            <input value={value} onChange={(e) => setValues((prev) => ({ ...prev, [key]: e.target.value }))} />
          </label>
        ))}
      </div>
      <div className="strategy-card-footer">
        <button className="btn btn-primary" onClick={handleSave} disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
        {error && <span className="inline-error">{error}</span>}
      </div>
    </div>
  );
}

const LOOKBACK_LABELS: Record<string, string> = { "1h": "1H", "24h": "24H", "7d": "7D", "30d": "30D", all: "All" };

function PortfolioCard({ portfolio }: { portfolio: Portfolio | null }) {
  if (portfolio === null) {
    return (
      <div className="account-row">
        <div className="stat">
          <span className="stat-label">Total Value</span>
          <span className="stat-value skeleton" style={{ width: "6rem" }} />
        </div>
        <div className="stat">
          <span className="stat-label">Cash</span>
          <span className="stat-value skeleton" style={{ width: "5rem" }} />
        </div>
        <div className="stat">
          <span className="stat-label">Positions Value</span>
          <span className="stat-value skeleton" style={{ width: "5rem" }} />
        </div>
      </div>
    );
  }
  return (
    <div>
      <div className="account-row" style={{ marginBottom: "0.75rem" }}>
        <div className="stat">
          <span className="stat-label">Total Value</span>
          <span className="stat-value">{portfolio.total_value !== null ? `$${portfolio.total_value.toFixed(4)}` : "--"}</span>
        </div>
        <div className="stat">
          <span className="stat-label">Cash</span>
          <span className="stat-value">{portfolio.cash_balance !== null ? `$${portfolio.cash_balance.toFixed(4)}` : "--"}</span>
        </div>
        <div className="stat">
          <span className="stat-label">Positions Value</span>
          <span className="stat-value">${portfolio.positions_value.toFixed(4)}</span>
        </div>
      </div>
      <div className="lookback-row">
        {Object.entries(LOOKBACK_LABELS).map(([key, label]) => {
          const delta = portfolio.lookbacks[key as keyof Portfolio["lookbacks"]];
          return (
            <div className="lookback-chip" key={key} title={delta?.partial && delta.baseline_as_of
              ? `Full ${label} history is not available yet. Change since ${new Date(delta.baseline_as_of).toLocaleString()}.`
              : undefined}>
              <span className="lookback-label">{label}</span>
              {delta?.available ? (
                <span className={delta.absolute! >= 0 ? "pos" : "neg"}>
                  {delta.absolute! >= 0 ? "+" : ""}
                  {delta.absolute!.toFixed(2)}
                  {delta.pct !== null && ` (${delta.pct >= 0 ? "+" : ""}${(delta.pct * 100).toFixed(2)}%)`}
                </span>
              ) : (
                <span className="muted">Insufficient data</span>
              )}
              {delta?.available && delta.partial && <span className="muted">Since tracking began</span>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

const WORKSPACES = [
  { id: "overview", label: "Overview", icon: "◫", title: "Your portfolio", description: "Balances, active positions, and orders in one place." },
  { id: "markets", label: "Markets", icon: "⌕", title: "Find your next market", description: "Explore outcomes, compare prices, and open an order ticket." },
  { id: "activity", label: "Activity", icon: "≋", title: "Trading activity", description: "Review completed positions, confirmed fills, and account performance." },
  { id: "watchlist", label: "Watchlist", icon: "☆", title: "Watchlist & alerts", description: "Follow the outcomes you care about and set price or liquidity alerts." },
  { id: "settings", label: "Settings", icon: "⚙", title: "Controls & settings", description: "Manage trading limits, strategy settings, and system health." },
] as const;
type Workspace = typeof WORKSPACES[number]["id"];
function currentWorkspace(): Workspace {
  const id = window.location.hash.slice(1);
  return WORKSPACES.find(item => item.id === id)?.id ?? "overview";
}

export default function Dashboard() {
  const [workspace, setWorkspace] = useState<Workspace>(currentWorkspace);
  const [activityView, setActivityView] = useState("history");
  useEffect(() => {
    const update = () => { setWorkspace(currentWorkspace()); window.scrollTo({ top: 0, behavior: "auto" }); };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  const activeWorkspace = WORKSPACES.find(item => item.id === workspace)!;

  const { snapshot, connected, acknowledgeOrder, acknowledgeRisk } = usePositionsSocket();
  const [orders, setOrders] = useState<OrderRow[] | null>(null);
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [strategies, setStrategies] = useState<StrategyConfigEntry[] | null>(null);
  const [runs, setRuns] = useState<RunLogEntry[] | null>(null);
  const [liveTrading, setLiveTrading] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exitTarget, setExitTarget] = useState<LivePosition | null>(null);
  const [exitBusy, setExitBusy] = useState(false);
  const [exitError, setExitError] = useState<string | null>(null);
  const [openTarget, setOpenTarget] = useState<{ market: MarketSummary; outcome: MarketOutcome } | null>(null);
  const [openBusy, setOpenBusy] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  const [trackTarget, setTrackTarget] = useState<LivePendingOrder | null>(null);
  const [trackBusy, setTrackBusy] = useState(false);
  const [trackError, setTrackError] = useState<string | null>(null);
  const [bulkTarget, setBulkTarget] = useState<{ mode: "selected" | "market"; orders: LivePendingOrder[] } | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [bulkResult, setBulkResult] = useState<BulkCancellationResult | null>(null);
  const intentBusyRef = useRef({ open: false, exit: false, edit: false });
  const [openCheckingId, setOpenCheckingId] = useState<string | null>(null);
  const [exitCheckingId, setExitCheckingId] = useState<string | null>(null);
  const [editCheckingId, setEditCheckingId] = useState<string | null>(null);
  const onSubmissionsResolved = useCallback((ids: string[]) => {
    setOpenCheckingId((id) => id && ids.includes(id) ? null : id);
    setExitCheckingId((id) => id && ids.includes(id) ? null : id);
    setEditCheckingId((id) => id && ids.includes(id) ? null : id);
  }, []);
  const [editTarget, setEditTarget] = useState<LivePendingOrder | null>(null);
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const { toasts, addToast, dismiss: dismissToast } = useToasts();

  // Tracks pending orders that disappear from the snapshot *because we asked
  // for it* (cancel, or the cancel half of an edit's cancel-replace) so the
  // fill-detection effect below doesn't mistake our own action for a fill.
  const expectedRemovalsRef = useRef<Set<number>>(new Set());
  const pendingInfoRef = useRef<Map<number, LivePendingOrder>>(new Map());
  const previousPendingIdsRef = useRef<Set<number> | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function refresh() {
      try {
        const [ordersData, portfolioData, strategiesData, runsData, liveStatusData] = await Promise.all([
          api.orders(),
          api.portfolio(),
          api.strategies(),
          api.runs(),
          api.liveStatus(),
        ]);
        if (cancelled) return;
        setOrders(ordersData);
        setPortfolio(portfolioData);
        setStrategies(strategiesData);
        setRuns(runsData);
        setLiveTrading(liveStatusData.live_trading);
        setError(null);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      }
    }

    refresh();
    const interval = setInterval(refresh, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  const account = snapshot?.account ?? null;
  const positions = snapshot?.positions ?? null;
  const pendingOrders = snapshot?.pending_orders ?? null;
  const [cancellingId, setCancellingId] = useState<number | null>(null);

  // Fill/cancel detection: the monitor loop only broadcasts *open* pending
  // orders, so an order that was open in the previous snapshot but is gone
  // from this one either filled, got cancelled by the monitor's own OCO
  // logic, or was cancelled/replaced by us just now (see
  // ``expectedRemovalsRef``, set right before we call cancel/edit). Anything
  // left over is an unattended change worth surfacing — most usefully, "your
  // limit order just filled" without you needing to keep refreshing the tab.
  useEffect(() => {
    if (!pendingOrders) return;
    const currentIds = new Set(pendingOrders.map((order) => order.id));
    pendingOrders.forEach((order) => pendingInfoRef.current.set(order.id, order));

    if (previousPendingIdsRef.current !== null) {
      previousPendingIdsRef.current.forEach((id) => {
        if (currentIds.has(id)) return;
        const info = pendingInfoRef.current.get(id);
        if (expectedRemovalsRef.current.has(id)) {
          expectedRemovalsRef.current.delete(id);
        } else if (info) {
          addToast(
            "success",
            `${info.purpose === "unmanaged" ? "Unmanaged order status changed" : "Order status changed"}: ${info.side} ${info.size.toFixed(4)} @ ${info.price.toFixed(4)} — ${info.question}${info.outcome ? ` [${info.outcome}]` : ""}`
          );
        }
        pendingInfoRef.current.delete(id);
      });
    }
    previousPendingIdsRef.current = currentIds;
  }, [pendingOrders, addToast]);

  async function handleTrackOrder(stopLoss: number, takeProfit: number) {
    if (!trackTarget) return;
    setTrackBusy(true);
    setTrackError(null);
    try {
      await api.trackPendingOrder(trackTarget.id, stopLoss, takeProfit);
      addToast("success", "Order tracking enabled. The position will be managed once it fills.");
      setTrackTarget(null);
    } catch (err) {
      setTrackError(err instanceof Error ? err.message : String(err));
    } finally {
      setTrackBusy(false);
    }
  }

  function openBulkCancel(mode: "selected" | "market", orders: LivePendingOrder[]) {
    setBulkError(null); setBulkResult(null); setBulkTarget({ mode, orders });
  }

  async function handleBulkCancel(request: BulkCancelRequest) {
    if (!bulkTarget) return;
    const affected = bulkTarget.orders.filter((order) => request.mode === "selected"
      ? request.orderIds.includes(order.id)
      : order.condition_id === request.market && (!request.assetId || order.token_id === request.assetId));
    affected.forEach((order) => expectedRemovalsRef.current.add(order.id));
    setBulkBusy(true); setBulkError(null);
    try {
      const result = request.mode === "selected"
        ? await api.cancelSelectedOrders(request.orderIds)
        : await api.cancelMarketOrders(request.market, request.assetId);
      result.results.forEach((row) => {
        if (row.id === null) return;
        if (row.status === "cancelled" || row.status === "filled") expectedRemovalsRef.current.add(row.id);
        else expectedRemovalsRef.current.delete(row.id);
      });
      setBulkResult(result);
      addToast("info", `Final order states: ${result.counts.cancelled} cancelled, ${result.counts.filled} filled, ${result.counts.not_cancelled + result.counts.unconfirmed + result.counts.not_found} unresolved.`);
    } catch (err) {
      affected.forEach((order) => expectedRemovalsRef.current.delete(order.id));
      setBulkError(err instanceof Error ? err.message : String(err));
    } finally { setBulkBusy(false); }
  }

  async function handleCancelPendingOrder(id: number) {
    setCancellingId(id);
    expectedRemovalsRef.current.add(id);
    const info = pendingInfoRef.current.get(id);
    try {
      const result=await api.cancelPendingOrder(id);
      acknowledgeOrder(id,result);
      addToast("info", `Order cancelled: ${info ? info.question : `#${id}`}`);
    } catch (err) {
      expectedRemovalsRef.current.delete(id);
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      addToast("error", `Cancel failed: ${message}`);
    } finally {
      setCancellingId(null);
    }
  }

  async function handleAdjustRisk(id: number, stopLoss: number, takeProfit: number, trailingStop:number|null,stopEnabled:boolean,profitEnabled:boolean) {
    await api.adjustRisk(id, { stop_loss_enabled:stopEnabled,take_profit_enabled:profitEnabled,stop_loss: stopLoss, take_profit: takeProfit, trailing_stop:trailingStop });
    acknowledgeRisk(id, {stop_loss_enabled:stopEnabled,take_profit_enabled:profitEnabled,stop_loss:stopLoss,take_profit:takeProfit,trailing_stop:trailingStop});
  }

  async function handleConfirmEditOrder(params: EditTerms) {
    if (!editTarget || intentBusyRef.current.edit) return;
    intentBusyRef.current.edit = true;
    setEditBusy(true);
    setEditError(null);
    if(params.price!==undefined||params.size!==undefined||params.timeInForce!==undefined||params.expiration!==undefined)expectedRemovalsRef.current.add(editTarget.id);
    try {
      const result = await api.editPendingOrder(editTarget.id, {
        time_in_force:params.timeInForce, expiration:params.expiration, trailing_stop:params.trailingStop,
        price: params.price,
        size: params.size,
        stop_loss_enabled:params.stopLossEnabled, take_profit_enabled:params.takeProfitEnabled,
        stop_loss: params.stopLoss,
        take_profit: params.takeProfit,
        confirm: true,
      });
      acknowledgeOrder(editTarget.id,result);
      addToast("success", `Order updated: ${editTarget.question}${editTarget.outcome ? ` [${editTarget.outcome}]` : ""}`);
      setEditTarget(null);
    } catch (err) {
      expectedRemovalsRef.current.delete(editTarget.id);
      const message = err instanceof Error ? err.message : String(err);
      setEditError(message);
      if (err instanceof SubmissionPendingError) {
        setEditCheckingId(err.requestId);
        addToast("info", "Checking replacement status. No duplicate replacement will be submitted.");
      } else addToast("error", `Edit failed: ${message}`);
    } finally {
      intentBusyRef.current.edit = false;
      setEditBusy(false);
    }
  }

  async function handleConfirmExit(params: Duration & { orderType: OrderType; limitPrice?: number; maxSlippage?: number }) {
    if (!exitTarget || intentBusyRef.current.exit) return;
    intentBusyRef.current.exit = true;
    setExitBusy(true);
    setExitError(null);
    try {
      const result = await api.exitPosition(exitTarget.id, {
        time_in_force:params.timeInForce, expiration:params.expiration,
        order_type: params.orderType,
        max_slippage: params.maxSlippage,
        limit_price: params.limitPrice,
        confirm: true,
      });
      addToast(
        "success",
        result.pending
          ? `Limit sell placed — waiting to fill: ${exitTarget.market}`
          : `Position closed: ${exitTarget.market}`
      );
      setExitTarget(null);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setExitError(message);
      if (err instanceof SubmissionPendingError) {
        setExitCheckingId(err.requestId);
        addToast("info", "Checking exit status. No duplicate order will be submitted.");
      } else addToast("error", `Exit failed: ${message}`);
    } finally {
      intentBusyRef.current.exit = false;
      setExitBusy(false);
    }
  }

  async function handleSaveStrategyConfig(key: string, config: Record<string, number | string>) {
    const updated = await api.updateStrategyConfig(key, config);
    setStrategies((prev) => (prev ? prev.map((s) => (s.strategy_key === key ? updated : s)) : prev));
  }

  async function handleConfirmOpen(params: Duration & {
    trailingStop?:number; stopLossEnabled?:boolean;takeProfitEnabled?:boolean;
    side: "buy" | "sell";
    orderType: OrderType;
    stake?: number;
    shares?: number;
    limitPrice?: number;
    stopLoss?: number;
    takeProfit?: number;
    maxSlippage?: number;
  }) {
    if (!openTarget || intentBusyRef.current.open) return;
    intentBusyRef.current.open = true;
    setOpenBusy(true);
    setOpenError(null);
    const label = `${openTarget.outcome.question} [${openTarget.outcome.outcome}]`;
    try {
      const result = await api.openPosition({
        side: params.side,
        condition_id: openTarget.outcome.condition_id,
        token_id: openTarget.outcome.token_id,
        question: openTarget.outcome.question,
        outcome: openTarget.outcome.outcome,
        time_in_force:params.timeInForce, expiration:params.expiration,
        order_type: params.orderType,
        trailing_stop:params.trailingStop,
        stake: params.stake,
        shares: params.shares,
        limit_price: params.limitPrice,
        stop_loss_enabled:params.stopLossEnabled, take_profit_enabled:params.takeProfitEnabled,
        stop_loss: params.stopLoss,
        take_profit: params.takeProfit,
        max_slippage: params.maxSlippage,
        confirm: true,
      });
      addToast(
        "success",
        result.pending ? `Limit ${params.side} placed — waiting to fill: ${label}` : `${params.side === "buy" ? "Buy" : "Sell"} submitted: ${label}`
      );
      setOpenTarget(null);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setOpenError(message);
      if (err instanceof SubmissionPendingError) {
        setOpenCheckingId(err.requestId);
        addToast("info", "Checking order status. Do not submit another order for this action.");
      } else addToast("error", `Order failed: ${message}`);
    } finally {
      intentBusyRef.current.open = false;
      setOpenBusy(false);
    }
  }

  const managedDefaults = strategies?.find((s) => s.strategy_key === "managed_team_bets")?.config ?? {};

  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace-content" onClick={event => { event.preventDefault(); document.getElementById("workspace-content")?.focus(); }}>Skip to content</a>
      <aside className="workspace-sidebar">
        <a className="workspace-brand" href="#overview"><span className="topbar-mark">TC</span><span>Trading Console<small>Prediction markets</small></span></a>
        <span className="nav-caption">Workspace</span>
        <nav aria-label="Main navigation">{WORKSPACES.map(item => <a key={item.id} href={`#${item.id}`} aria-current={workspace === item.id ? "page" : undefined}>
          <span className="nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span>
          {item.id === "overview" && !!positions?.length && <span className="nav-count">{positions.length}</span>}
        </a>)}</nav>
        <div className="sidebar-note"><span className="nav-caption">Trading environment</span>
          <strong>{liveTrading === true ? "Live trading" : liveTrading === false ? "Read-only mode" : "Checking connection"}</strong>
          <p>{liveTrading ? "Order confirmations use real funds." : "Orders require live trading to be enabled."}</p>
        </div>
      </aside>
      <main className="page workspace-main" id="workspace-content" tabIndex={-1}>
        <header className="workspace-header">
          <div><span className="eyebrow">Workspace / {activeWorkspace.label}</span><h1>{activeWorkspace.title}</h1><p className="muted">{activeWorkspace.description}</p></div>
          <div className="header-actions"><a className="btn btn-primary" href="#markets">+ New order</a>
            <span className="status"><span className={`status-dot ${connected ? "on" : ""}`} />{connected ? "Live updates" : "Reconnecting…"}</span>
            <TradingDeskConnection />
          </div>
        </header>
        {liveTrading !== null && <div className={`banner environment-banner ${liveTrading ? "warn" : "ok"}`}>
          <strong>{liveTrading ? "Live trading" : "Read-only mode"}</strong><span>{liveTrading ? "Order confirmations place real trades." : "Order placement, cancellation, and automatic exits are disabled."}</span>
          {snapshot && <time className="last-updated">Updated {new Date(snapshot.updated_at).toLocaleTimeString()}</time>}
        </div>}
        {snapshot?.order_sync_error && <div className="banner warn">{snapshot.order_sync_error}</div>}
        {error && <div className="banner error">Failed to reach backend: {error}</div>}
        <SubmissionStatusPanel compact={workspace !== "activity" || activityView !== "submissions"} onResolved={onSubmissionsResolved} />
        <section hidden={workspace !== "overview"} aria-label="Portfolio overview" className="workspace-section">
          <div className="overview-summary"><div className="card">
        <div className="card-title">Account</div>
        {account === null ? (
          <div className="account-row">
            <div className="stat">
              <span className="stat-label">Balance</span>
              <span className="stat-value skeleton" style={{ width: "5rem" }} />
            </div>
            <div className="stat">
              <span className="stat-label">Allowances</span>
              <span className="stat-value skeleton" style={{ width: "3rem" }} />
            </div>
          </div>
        ) : account.available ? (
          <div className="account-row">
            <div className="stat">
              <span className="stat-label">Balance</span>
              <span className="stat-value">${account.balance?.toFixed(4)}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Allowances</span>
              <span className="stat-value">
                {account.allowances_enabled}/{account.allowances_total}
              </span>
            </div>
          </div>
        ) : (
          <p className="inline-error">Balance unavailable</p>
        )}
      </div> <div className="card">
        <div className="card-title">Portfolio</div>
        <PortfolioCard portfolio={portfolio} />
      </div></div>
          <div className="card">
        <div className="card-title">
          Open Positions
          {positions && <span className="muted">{positions.length} open</span>}
        </div>
        {positions === null ? (
          <p className="muted">Connecting…</p>
        ) : positions.length === 0 ? (
          <p className="muted">No open positions.</p>
        ) : (
          <PositionsTable positions={positions} onAdjustRisk={handleAdjustRisk} onExit={(position) => { setExitCheckingId(null); setExitError(null); setExitTarget(position); }} />
        )}
      </div>
          <div className="card">
        <div className="card-title">
          Open Orders
          {pendingOrders && <span className="muted">{pendingOrders.length} pending</span>}
        </div>
        <details className="help-disclosure"><summary>About tracked and unmanaged orders</summary><p>Orders found on the exchange remain unmanaged until you choose Track. They can still fill when live trading is disabled.</p></details>
        {pendingOrders === null ? (
          <p className="muted">Connecting…</p>
        ) : pendingOrders.length === 0 ? (
          <p className="muted">No pending limit orders.</p>
        ) : (
          <PendingOrdersTable
            orders={pendingOrders}
            onEdit={(order) => { setEditCheckingId(null); setEditError(null); setEditTarget(order); }}
            onTrack={(order) => { setTrackError(null); setTrackTarget(order); }}
            onCancel={handleCancelPendingOrder}
            cancellingId={cancellingId}
            canCancel={liveTrading === true}
            bulkBusy={bulkBusy}
            onCancelSelected={(orders) => openBulkCancel("selected", orders)}
            onCancelMarket={() => openBulkCancel("market", pendingOrders)}
          />
        )}
      </div>
        </section>
        <section hidden={workspace !== "markets"} aria-label="Market discovery" className="workspace-section"><div className="card">
        <div className="card-title">Market discovery <span className="muted">Polymarket</span></div>
        <MarketBrowser active={workspace==="markets"} onSelectOutcome={(market, outcome) => { setOpenCheckingId(null); setOpenError(null); setOpenTarget({ market, outcome }); }} />
      </div></section>
        <section hidden={workspace !== "activity"} aria-label="Trading activity" className="workspace-section">
          <nav className="section-tabs" aria-label="Activity views">{[["history","Closed positions"],["fills","Executions"],["performance","Performance & funding"],["submissions","Submissions"]].map(([id,label]) =>
            <button key={id} className={activityView === id ? "active" : ""} onClick={() => setActivityView(id)} aria-pressed={activityView === id}>{label}</button>)}</nav>
          <div hidden={activityView !== "history"}><div className="card">
        <div className="card-title">Order History</div>
        <details className="help-disclosure"><summary>How profit and fees are calculated</summary><p>Confirmed fills with average entry/exit prices. Net PnL subtracts recorded trading fees; unavailable fees or incomplete cost basis leave net PnL blank. Resolved holdings show settlement entitlement, not proof of redemption. Deposits, transfers, and redemption costs are excluded.</p></details>
        {orders === null ? (
          <p className="muted">Loading…</p>
        ) : orders.length === 0 ? (
          <p className="muted">No closed positions yet.</p>
        ) : (
          <OrderHistoryTable orders={orders} />
        )}
      </div></div>
          <div hidden={activityView !== "fills"}><ExecutionHistory /></div>
          <div hidden={activityView !== "performance"}><TradingTools section="performance" /></div>
          {activityView === "submissions" && <p className="muted">Saved submissions are shown above. Uncertain orders remain visible across the workspace until reviewed.</p>}
        </section>
        <section hidden={workspace !== "watchlist"} aria-label="Watchlist" className="workspace-section"><TradingTools section="watchlist" /></section>
        <section hidden={workspace !== "settings"} aria-label="Settings" className="workspace-section">
          <TradingTools section="settings" />
          <details className="card"><summary className="card-title">Strategy configuration</summary><div className="card">
        <div className="card-title">Strategy Config</div>
        {strategies === null ? (
          <p className="muted">Loading…</p>
        ) : (
          strategies.map((strategy) => (
            <StrategyConfigEditor key={strategy.strategy_key} entry={strategy} onSave={(config) => handleSaveStrategyConfig(strategy.strategy_key, config)} />
          ))
        )}
      </div></details>
          <details className="card"><summary className="card-title">Run history</summary><div className="card">
        <div className="card-title">Run History</div>
        {runs === null ? (
          <p className="muted">Loading…</p>
        ) : runs.length === 0 ? (
          <p className="muted">No runs logged yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Strategy</th>
                  <th>Action</th>
                  <th>Live</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id}>
                    <td>{new Date(run.created_at).toLocaleString()}</td>
                    <td>{run.strategy_key}</td>
                    <td>{run.action}</td>
                    <td>
                      <span className={`badge ${run.live ? "stop" : "neutral"}`}>{run.live ? "live" : "dry-run"}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div></details>
        </section>
      {exitTarget && (
        <ExitModal
          position={exitTarget}
          busy={exitBusy}
          checking={exitCheckingId !== null}
          error={exitError}
          onConfirm={handleConfirmExit}
          onCancel={() => {
            setExitTarget(null);
            setExitError(null);
          }}
        />
      )}

      {editTarget && (
        <EditOrderModal
          active={pendingOrders===null||pendingOrders.some(o=>o.id===editTarget.id)}
          order={pendingOrders?.find(o=>o.id===editTarget.id)??editTarget}
          busy={editBusy}
          checking={editCheckingId !== null}
          error={editError}
          onConfirm={handleConfirmEditOrder}
          onCancel={() => {
            setEditTarget(null);
            setEditError(null);
          }}
        />
      )}

      {openTarget && (
        <OpenPositionModal
          market={openTarget.market}
          outcome={openTarget.outcome}
          defaultStake={Number(managedDefaults.stake ?? 5)}
          defaultStopLoss={Number(managedDefaults.stop_loss ?? 0.2)}
          defaultTakeProfit={Number(managedDefaults.take_profit ?? 0.5)}
          busy={openBusy}
          checking={openCheckingId !== null}
          error={openError}
          onConfirm={handleConfirmOpen}
          onCancel={() => {
            setOpenTarget(null);
            setOpenError(null);
          }}
        />
      )}

      {trackTarget && <TrackOrderModal order={trackTarget} busy={trackBusy} error={trackError}
        onConfirm={handleTrackOrder} onCancel={() => { setTrackTarget(null); setTrackError(null); }} />}

      {bulkTarget && <BulkCancelModal mode={bulkTarget.mode} orders={bulkTarget.orders} busy={bulkBusy}
        error={bulkError} result={bulkResult} onConfirm={handleBulkCancel}
        onClose={() => { setBulkTarget(null); setBulkResult(null); setBulkError(null); }} />}

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
      </main>
    </div>
  );
}
