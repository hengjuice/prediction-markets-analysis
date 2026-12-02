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
import { DockviewReact, themeLightSpaced, type DockviewApi, type DockviewReadyEvent, type DockviewTheme, type IWatermarkPanelProps } from "dockview-react";
import "dockview-react/dist/styles/dockview.css";
import OpenPositionModal from "../components/OpenPositionModal";
import ExitModal from "../components/ExitModal";
import type { Duration } from "../components/orderDurationRules";
import EditOrderModal, { type EditTerms } from "../components/EditOrderModal";
import ToastStack from "../components/ToastStack";
import TrackOrderModal from "../components/TrackOrderModal";
import BulkCancelModal, { type BulkCancelRequest } from "../components/BulkCancelModal";
import TradingDeskConnection from "../components/TradingDeskConnection";
import SubmissionStatusPanel from "../components/SubmissionStatusPanel";
import { DashboardContext, type DashboardState } from "../workspace/DashboardContext";
import { PANEL_COMPONENTS } from "../workspace/panelComponents";
import { PANELS, type PanelId } from "../workspace/panelRegistry";
import { PRESETS, applyPreset, loadLayout, saveLayout, showPanel, type PresetId } from "../workspace/layouts";
import "./Dashboard.css";
import "./Workspace.css";
import "../workspace/Dock.css";

const POLL_INTERVAL_MS = 30_000;
const DARK_QUERY = "(prefers-color-scheme: dark)";

/** Dockview's spaced theme, recoloured from the app's own tokens in Dock.css. */
function useDockTheme(): DockviewTheme {
  const [dark, setDark] = useState(() => window.matchMedia(DARK_QUERY).matches);
  useEffect(() => {
    const query = window.matchMedia(DARK_QUERY);
    const update = () => setDark(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return { ...themeLightSpaced, name: "console", colorScheme: dark ? "dark" : "light", gap: 8 };
}

function EmptyWorkspace({ containerApi }: IWatermarkPanelProps) {
  return <div className="dock-empty">
    <h2>No panels open</h2>
    <p>Pick a layout, or open individual panels from the Panels menu.</p>
    <div>{PRESETS.map(preset => <button key={preset.id} className="btn" onClick={() => applyPreset(containerApi, preset.id)}>{preset.label} layout</button>)}</div>
  </div>;
}

function PanelMenu({ dock }: { dock: DockviewApi | null }) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const menuRef = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (!dock) return;
    const sync = () => setOpen(new Set(dock.panels.map(panel => panel.id)));
    sync();
    const subscriptions = [dock.onDidAddPanel(sync), dock.onDidRemovePanel(sync)];
    return () => subscriptions.forEach(subscription => subscription.dispose());
  }, [dock]);
  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (menuRef.current?.open && !menuRef.current.contains(event.target as Node)) menuRef.current.open = false;
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, []);
  function choose(id: PanelId) {
    if (!dock) return;
    showPanel(dock, id);
    if (menuRef.current) menuRef.current.open = false;
  }
  const groups = [...new Set(PANELS.map(panel => panel.group))];
  return <details className="panel-menu" ref={menuRef}>
    <summary className="btn">Panels <span aria-hidden="true">▾</span></summary>
    <div className="panel-menu-list" role="menu">
      {groups.map(group => <div key={group} role="group" aria-label={group}>
        <span className="nav-caption">{group}</span>
        {PANELS.filter(panel => panel.group === group).map(panel =>
          <button key={panel.id} role="menuitem" onClick={() => choose(panel.id)} disabled={!dock}>
            <span className={`panel-menu-check ${open.has(panel.id) ? "on" : ""}`} aria-hidden="true" />
            <span><strong>{panel.title}</strong><small>{panel.description}</small></span>
            <span className="panel-menu-action">{open.has(panel.id) ? "Show" : "Open"}</span>
          </button>)}
      </div>)}
    </div>
  </details>;
}

export default function Dashboard() {
  const dockTheme = useDockTheme();
  const [dock, setDock] = useState<DockviewApi | null>(null);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const onDockReady = useCallback((event: DockviewReadyEvent) => {
    const dockApi = event.api;
    if (!loadLayout(dockApi)) applyPreset(dockApi, "trading");
    dockApi.onDidLayoutChange(() => {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => saveLayout(dockApi), 300);
    });
    setDock(dockApi);
  }, []);

  function choosePreset(preset: PresetId) {
    if (dock) applyPreset(dock, preset);
  }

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

  const dashboard: DashboardState = {
    account, portfolio, positions, pendingOrders, orders, strategies, runs, liveTrading, cancellingId, bulkBusy,
    onAdjustRisk: handleAdjustRisk,
    onExit: (position) => { setExitCheckingId(null); setExitError(null); setExitTarget(position); },
    onEditOrder: (order) => { setEditCheckingId(null); setEditError(null); setEditTarget(order); },
    onTrackOrder: (order) => { setTrackError(null); setTrackTarget(order); },
    onCancelOrder: handleCancelPendingOrder,
    onBulkCancel: openBulkCancel,
    onSelectOutcome: (market, outcome) => { setOpenCheckingId(null); setOpenError(null); setOpenTarget({ market, outcome }); },
    onSaveStrategyConfig: handleSaveStrategyConfig,
    onSubmissionsResolved,
  };

  return (
    <div className="console-shell">
      <a className="skip-link" href="#workspace-content" onClick={event => { event.preventDefault(); document.getElementById("workspace-content")?.focus(); }}>Skip to workspace</a>
      <header className="console-bar">
        <div className="console-brand"><span className="topbar-mark">TC</span><span>Trading Console<small>Prediction markets</small></span></div>
        <nav className="preset-switch" aria-label="Workspace layouts">
          <span className="nav-caption">Layout</span>
          {PRESETS.map(preset => <button key={preset.id} title={`${preset.description}. Replaces the current arrangement.`} onClick={() => choosePreset(preset.id)} disabled={!dock}>{preset.label}</button>)}
        </nav>
        <PanelMenu dock={dock} />
        <div className="console-status">
          {liveTrading !== null && <span className={`env-pill ${liveTrading ? "live" : "read-only"}`}
            title={liveTrading ? "Order confirmations place real trades." : "Order placement, cancellation, and automatic exits are disabled."}>
            {liveTrading ? "Live trading" : "Read-only mode"}</span>}
          <span className="status"><span className={`status-dot ${connected ? "on" : ""}`} />{connected ? "Live updates" : "Reconnecting…"}</span>
          <TradingDeskConnection />
          {snapshot && <time className="last-updated">Updated {new Date(snapshot.updated_at).toLocaleTimeString()}</time>}
        </div>
        <button className="btn btn-primary" disabled={!dock} onClick={() => dock && showPanel(dock, "markets")}>+ New order</button>
      </header>
      {(snapshot?.order_sync_error || error) && <div className="console-banners">
        {snapshot?.order_sync_error && <div className="banner warn">{snapshot.order_sync_error}</div>}
        {error && <div className="banner error">Failed to reach backend: {error}</div>}
      </div>}
      <div className="attention-strip"><SubmissionStatusPanel compact onResolved={onSubmissionsResolved} /></div>
      <main className="dock-host" id="workspace-content" tabIndex={-1} aria-label="Workspace">
        <DashboardContext.Provider value={dashboard}>
          <DockviewReact
            theme={dockTheme}
            components={PANEL_COMPONENTS}
            watermarkComponent={EmptyWorkspace}
            onReady={onDockReady}
          />
        </DashboardContext.Provider>
      </main>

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
    </div>
  );
}
