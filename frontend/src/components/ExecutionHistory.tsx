import { Fragment, useEffect, useState } from "react";
import { api, type ExecutionReport, type ExecutionFill } from "../api/client";

const money = (value: number | null) => value === null ? "Unavailable" : `$${value.toFixed(4)}`;

function FillDetails({ orderId }: { orderId: string }) {
  const [fills, setFills] = useState<ExecutionFill[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void api.executionFills(orderId, controller.signal).then(setFills).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [orderId]);
  if (error) return <p className="inline-error">Fill details could not be loaded. Close and reopen to retry.</p>;
  if (!fills) return <p className="muted">Loading fills…</p>;
  return <div><p>Exchange order: {orderId}</p><table>
    <thead><tr><th>Matched</th><th>Role</th><th>Shares</th><th>Price</th><th>Fee</th><th>Fee source</th><th>Trade reference</th></tr></thead>
    <tbody>{fills.map((fill) => <tr key={fill.fill_key}>
      <td>{new Date(fill.matched_at).toLocaleString()}</td><td>{fill.role}</td>
      <td>{fill.shares.toFixed(6)}</td><td>{fill.price.toFixed(4)}</td>
      <td>{money(fill.fee)}</td><td>{fill.fee_source ?? "Unavailable"}</td><td>{fill.trade_id}</td>
    </tr>)}</tbody>
  </table></div>;
}

export default function ExecutionHistory() {
  const [report, setReport] = useState<ExecutionReport | null>(null);
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      try {
        const result = await api.executions(offset, controller.signal, 15);
        if (!controller.signal.aborted) { setReport(result); setError(null); }
      } catch {
        if (!controller.signal.aborted) setError("Execution history is unavailable. Any displayed results are cached.");
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }
    void refresh();
    return () => { controller.abort(); if (timer !== undefined) clearTimeout(timer); };
  }, [offset]);
  async function sync() {
    setSyncing(true); setNotice(null);
    try { await api.syncExecutions(); setNotice("Sync requested. Results update as pages arrive."); }
    catch { setError("Could not request a sync. The regular background sync will retry."); }
    finally { setSyncing(false); }
  }
  function page(next: number) { setOffset(next); setReport(null); setExpanded(null); }
  const status = report?.sync;
  return <div className="card">
    <div className="card-title">Confirmed executions</div>
    <details className="help-disclosure"><summary>About execution prices, fees, and slippage</summary><p>Actual fills grouped by exchange order. Fees appear only when reported; missing fees are unavailable.
      Positive slippage means a worse price than the saved quote or limit. An order may still be partially filled.</p></details>
    <button className="btn btn-small" disabled={syncing || status?.status === "SCANNING"} onClick={sync}>
      {syncing ? "Requesting…" : "Sync fills"}</button>
    {notice && <p className="muted" role="status">{notice}</p>}
    {status && <p className="muted" role="status">{status.status === "SCANNING" ? "Syncing history" : status.status === "IDLE" ? "Sync idle" : status.status === "ERROR" ? "Sync failed" : "Waiting for sync"}
      {` · ${report.total_fills} confirmed fills · ${report.total_orders} orders · ${status.page_count} pages in latest scan`}
      {status.last_complete_at && ` · Last scan finished ${new Date(status.last_complete_at).toLocaleString()}`}</p>}
    {status && !status.history_complete && <p className="inline-error">History coverage is incomplete. Cost basis and net PnL may be unavailable.</p>}
    {!!status?.skipped_count && <p className="inline-error">{status.skipped_count} records could not be attributed or parsed. They are excluded from totals.</p>}
    {status?.error && <p className="inline-error">{status.error}</p>}
    {error && <p className="inline-error">{error}</p>}
    {!report ? <p className="muted">Loading execution history…</p> : report.orders.length === 0 ?
      <p className="muted">No confirmed fills on this page yet.</p> : <div className="table-wrap"><table>
        <thead><tr><th>Last fill</th><th>Market / outcome</th><th>Side</th><th>Shares</th><th>Average price</th><th>Notional</th><th>Fees</th><th>Net cash</th><th>Reference</th><th>Slippage</th><th>Fills</th></tr></thead>
        <tbody>{report.orders.map((row) => <Fragment key={row.order_id}>
          <tr><td>{new Date(row.last_fill_at).toLocaleString()}</td><td className="market-cell">{row.market} · {row.outcome ?? "Unknown"}</td>
            <td>{row.side.toUpperCase()}</td><td>{row.shares.toFixed(6)}</td><td>{row.average_price.toFixed(4)}</td>
            <td>{money(row.notional)}</td><td>{money(row.fees)}</td><td>{money(row.net_cash)}</td>
            <td>{row.reference_price === null ? "Unavailable" : `${row.reference_type}: ${row.reference_price.toFixed(4)}`}</td>
            <td>{row.slippage_pct === null ? "Unavailable" : `${(row.slippage_pct * 100).toFixed(2)}%`}</td>
            <td><button className="btn btn-small" aria-expanded={expanded === row.order_id}
              onClick={() => setExpanded(expanded === row.order_id ? null : row.order_id)}>{row.fill_count} · {expanded === row.order_id ? "Hide" : "Details"}</button></td>
          </tr>
          {expanded === row.order_id && <tr><td colSpan={11}><FillDetails orderId={row.order_id} /></td></tr>}
        </Fragment>)}</tbody>
      </table></div>}
    <div className="strategy-card-footer">
      <button className="btn btn-small" disabled={offset === 0} onClick={() => page(Math.max(0, offset - 15))}>Previous</button>
      <span>{report ? `${report.total_orders ? offset + 1 : 0}–${Math.min(offset + 15, report.total_orders)} of ${report.total_orders} orders` : `Page ${Math.floor(offset / 15) + 1}`}</span>
      <button className="btn btn-small" disabled={!report || offset + 15 >= report.total_orders} onClick={() => page(offset + 15)}>Next</button>
    </div>
  </div>;
}
