import { useEffect, useRef, useState } from "react";
import {
  api,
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
import EditOrderModal from "../components/EditOrderModal";
import ToastStack from "../components/ToastStack";
import "./Dashboard.css";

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
      <div className="strategy-card-title">{entry.strategy_key}</div>
      <div className="field-grid">
        {Object.entries(values).map(([key, value]) => (
          <label key={key}>
            {key}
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
            <div className="lookback-chip" key={key}>
              <span className="lookback-label">{label}</span>
              {delta?.available ? (
                <span className={delta.absolute! >= 0 ? "pos" : "neg"}>
                  {delta.absolute! >= 0 ? "+" : ""}
                  {delta.absolute!.toFixed(2)} ({delta.pct! >= 0 ? "+" : ""}
                  {(delta.pct! * 100).toFixed(2)}%)
                </span>
              ) : (
                <span className="muted">--</span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function Dashboard() {
  const { snapshot, connected } = usePositionsSocket();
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
            `Order filled: ${info.side} ${info.size.toFixed(4)} @ ${info.price.toFixed(4)} — ${info.question}${info.outcome ? ` [${info.outcome}]` : ""}`
          );
        }
        pendingInfoRef.current.delete(id);
      });
    }
    previousPendingIdsRef.current = currentIds;
  }, [pendingOrders, addToast]);

  async function handleCancelPendingOrder(id: number) {
    setCancellingId(id);
    expectedRemovalsRef.current.add(id);
    const info = pendingInfoRef.current.get(id);
    try {
      await api.cancelPendingOrder(id);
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

  async function handleAdjustRisk(id: number, stopLoss: number, takeProfit: number) {
    await api.adjustRisk(id, { stop_loss: stopLoss, take_profit: takeProfit });
  }

  async function handleConfirmEditOrder(params: {
    price?: number;
    size?: number;
    stopLoss?: number;
    takeProfit?: number;
  }) {
    if (!editTarget) return;
    setEditBusy(true);
    setEditError(null);
    expectedRemovalsRef.current.add(editTarget.id);
    try {
      await api.editPendingOrder(editTarget.id, {
        price: params.price,
        size: params.size,
        stop_loss: params.stopLoss,
        take_profit: params.takeProfit,
        confirm: true,
      });
      addToast("success", `Order updated: ${editTarget.question}${editTarget.outcome ? ` [${editTarget.outcome}]` : ""}`);
      setEditTarget(null);
    } catch (err) {
      expectedRemovalsRef.current.delete(editTarget.id);
      const message = err instanceof Error ? err.message : String(err);
      setEditError(message);
      addToast("error", `Edit failed: ${message}`);
    } finally {
      setEditBusy(false);
    }
  }

  async function handleConfirmExit(params: { orderType: OrderType; limitPrice?: number }) {
    if (!exitTarget) return;
    setExitBusy(true);
    setExitError(null);
    try {
      const result = await api.exitPosition(exitTarget.id, {
        order_type: params.orderType,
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
      addToast("error", `Exit failed: ${message}`);
    } finally {
      setExitBusy(false);
    }
  }

  async function handleSaveStrategyConfig(key: string, config: Record<string, number | string>) {
    const updated = await api.updateStrategyConfig(key, config);
    setStrategies((prev) => (prev ? prev.map((s) => (s.strategy_key === key ? updated : s)) : prev));
  }

  async function handleConfirmOpen(params: {
    orderType: OrderType;
    stake?: number;
    shares?: number;
    limitPrice?: number;
    stopLoss: number;
    takeProfit: number;
  }) {
    if (!openTarget) return;
    setOpenBusy(true);
    setOpenError(null);
    const label = `${openTarget.outcome.question} [${openTarget.outcome.outcome}]`;
    try {
      const result = await api.openPosition({
        condition_id: openTarget.outcome.condition_id,
        token_id: openTarget.outcome.token_id,
        question: openTarget.outcome.question,
        outcome: openTarget.outcome.outcome,
        order_type: params.orderType,
        stake: params.stake,
        shares: params.shares,
        limit_price: params.limitPrice,
        stop_loss: params.stopLoss,
        take_profit: params.takeProfit,
        confirm: true,
      });
      addToast(
        "success",
        result.pending ? `Limit buy placed — waiting to fill: ${label}` : `Position opened: ${label}`
      );
      setOpenTarget(null);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setOpenError(message);
      addToast("error", `Open failed: ${message}`);
    } finally {
      setOpenBusy(false);
    }
  }

  const managedDefaults = strategies?.find((s) => s.strategy_key === "managed_team_bets")?.config ?? {};

  return (
    <div className="page">
      <div className="topbar">
        <div className="topbar-brand">
          <span className="topbar-mark">TC</span>
          <h1>Trading Console</h1>
        </div>
        <span className="status">
          <span className={`status-dot ${connected ? "on" : ""}`} />
          {connected ? "live" : "reconnecting…"}
          {snapshot ? ` · updated ${new Date(snapshot.updated_at).toLocaleTimeString()}` : ""}
        </span>
      </div>

      {liveTrading !== null && (
        <div className={`banner ${liveTrading ? "warn" : "ok"}`}>
          {liveTrading
            ? "LIVE TRADING is enabled for this backend — manual actions place real orders."
            : "Live trading is disabled for this backend — manual/live actions will be rejected server-side."}
        </div>
      )}

      {error && <div className="banner error">Failed to reach backend: {error}</div>}

      <div className="card">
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
      </div>

      <div className="card">
        <div className="card-title">Portfolio</div>
        <PortfolioCard portfolio={portfolio} />
      </div>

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
          <PositionsTable positions={positions} onAdjustRisk={handleAdjustRisk} onExit={setExitTarget} />
        )}
      </div>

      <div className="card">
        <div className="card-title">
          Open Orders
          {pendingOrders && <span className="muted">{pendingOrders.length} pending</span>}
        </div>
        {pendingOrders === null ? (
          <p className="muted">Connecting…</p>
        ) : pendingOrders.length === 0 ? (
          <p className="muted">No pending limit orders.</p>
        ) : (
          <PendingOrdersTable
            orders={pendingOrders}
            onEdit={setEditTarget}
            onCancel={handleCancelPendingOrder}
            cancellingId={cancellingId}
          />
        )}
      </div>

      <div className="card">
        <div className="card-title">Open a Position</div>
        <MarketBrowser onSelectOutcome={(market, outcome) => setOpenTarget({ market, outcome })} />
      </div>

      <div className="card">
        <div className="card-title">Order History</div>
        {orders === null ? (
          <p className="muted">Loading…</p>
        ) : orders.length === 0 ? (
          <p className="muted">No closed positions yet.</p>
        ) : (
          <OrderHistoryTable orders={orders} />
        )}
      </div>

      <div className="card">
        <div className="card-title">Strategy Config</div>
        {strategies === null ? (
          <p className="muted">Loading…</p>
        ) : (
          strategies.map((strategy) => (
            <StrategyConfigEditor key={strategy.strategy_key} entry={strategy} onSave={(config) => handleSaveStrategyConfig(strategy.strategy_key, config)} />
          ))
        )}
      </div>

      <div className="card">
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
      </div>

      {exitTarget && (
        <ExitModal
          position={exitTarget}
          busy={exitBusy}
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
          order={editTarget}
          busy={editBusy}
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
          error={openError}
          onConfirm={handleConfirmOpen}
          onCancel={() => {
            setOpenTarget(null);
            setOpenError(null);
          }}
        />
      )}

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
