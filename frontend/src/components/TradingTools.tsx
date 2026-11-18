import { useEffect, useState } from "react";
import { api } from "../api/client";

interface Policy {
  enabled: boolean; paused_buys: boolean; max_order_value: number | null; max_market_exposure: number | null;
  max_total_exposure: number | null; max_open_orders: number | null; max_daily_loss: number | null;
  max_slippage: number; max_spread: number;
}
interface Watch { token_id: string; label: string; condition_id?: string | null; above?: number | null; below?: number | null;
  max_spread?: number | null; min_depth?: number | null; ending_within_hours?: number | null }
interface Alert { id: number; label: string; message: string; price: number | null; created_at: string }
interface Performance { gross_realized: number | null; net_realized: number | null; daily_net_realized: number | null;
  gross_unrealized: number | null; fees: number | null; net_recorded_funding: number; notes: string[];
  cash_flows: { reference: string; amount: number; note: string; occurred_at: string }[];
  strategy_results: Record<string, { gross_realized: number | null; net_realized: number | null; cycles: number }>;
  strategies: Record<string, { fills: number; notional: number; fees: number | null }> }
interface Diagnostics { account_stream: string; last_account_event: string | null; open_orders: number; unresolved_submissions: number;
  fill_sync: { status: string; last_complete_at: string | null }; read_retry_policy: string }
const money = (value: number | null) => value == null ? "Unavailable" : `$${value.toFixed(4)}`;

function useResource<T>(path: string, interval = 15000, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function run() {
      try { const result = await api.toolGet<T>(path, controller.signal); if (!controller.signal.aborted) { setData(result); setError(null); } }
      catch { if (!controller.signal.aborted) setError("Refresh failed. Displayed data may be stale."); }
      finally { if (!controller.signal.aborted) timer = setTimeout(run, interval); }
    }
    void run();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, interval, version, enabled]);
  return { data, error, refresh: () => setVersion(v => v + 1) };
}

function RiskEditor() {
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { void api.toolGet<Policy>("risk").then(setPolicy).catch(() => setMessage("Risk policy could not load.")); }, []);
  async function save(next: Policy) {
    setBusy(true); setMessage("");
    try { setPolicy(await api.toolSend<Policy>("risk", next, "PUT")); setMessage("Policy saved and active for the next order."); }
    catch (e) { setMessage(e instanceof Error ? e.message : "Could not save policy"); }
    finally { setBusy(false); }
  }
  const fields: [keyof Policy, string][] = [["max_order_value", "Maximum buy value ($)"], ["max_market_exposure", "Maximum market exposure ($, all outcomes)"],
    ["max_total_exposure", "Maximum managed exposure ($)"], ["max_open_orders", "Maximum outstanding orders"],
    ["max_daily_loss", "Daily realized loss limit ($, UTC)"], ["max_slippage", "Quote slippage tolerance (fraction)"], ["max_spread", "Maximum spread (price units)"]];
  return <section className="card"><div className="card-title">Trading controls</div>
    <p className="muted">Limits cover orders submitted through this app. Enable checks after choosing limits; blank dollar limits are unlimited.
      Pausing buys takes effect independently of the other limits. Sells and cancellations remain available. A pre-submit slippage check cannot guarantee the final market fill price; use a limit order for a price boundary.</p>
    {policy && <form onSubmit={e => { e.preventDefault(); void save(policy); }}>
      <button type="button" className="btn btn-danger" disabled={busy} onClick={() => save({ ...policy, paused_buys: !policy.paused_buys })}>{policy.paused_buys ? "Resume new buys" : "Pause new buys"}</button>
      <label><input type="checkbox" checked={policy.enabled} onChange={e => setPolicy({ ...policy, enabled: e.target.checked })} /> Enable shared execution and risk checks</label>
      <div className="field-grid">{fields.map(([key, label]) => <label key={key}>{label}<input type="number" min="0" step={key === "max_open_orders" ? "1" : "0.001"}
        value={policy[key] == null ? "" : String(policy[key])} onChange={e => setPolicy({ ...policy, [key]: e.target.value === "" ? null : Number(e.target.value) })} /></label>)}</div>
      <button className="btn btn-primary" disabled={busy}>Save controls</button>
    </form>}{message && <p role="status">{message}</p>}
  </section>;
}

function Watchlist() {
  const watches = useResource<Watch[]>("watches");
  const [editing, setEditing] = useState(false);
  const alerts = useResource<Alert[]>("alerts");
  const [draft, setDraft] = useState<Watch>({ token_id: "", label: "", condition_id: "" });
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true); setMessage("");
    try { await api.toolSend("watches", draft, "PUT"); watches.refresh(); setEditing(false); setMessage("Watch saved. Alerts are checked every 30 seconds while the backend runs."); }
    catch (e) { setMessage(String(e)); }
    finally { setBusy(false); }
  }
  async function remove(token: string) {
    try { await api.toolSend(`watches/${encodeURIComponent(token)}`, {}, "DELETE"); watches.refresh(); }
    catch (e) { setMessage(String(e)); }
  }
  return <section className="card"><div className="card-title">Watchlist and alerts</div>
    <p className="muted">Use “Watch” on an outcome in market search to add it here. Alerts stay inside this dashboard; no messages or trades are sent.</p>
    {watches.error && <p className="inline-error">{watches.error}</p>}
    {watches.data?.length === 0 && <p className="muted">No watched outcomes yet. Choose Watch on a market or add an outcome below.</p>}
    <div className="bulk-order-list">{watches.data?.map(w => <div className="bulk-order-row" key={w.token_id}><strong>{w.label}</strong>
      <span>{w.token_id}</span><button className="btn btn-small" onClick={() => { setDraft(w); setEditing(true); }}>Edit alerts</button><button className="btn btn-small" onClick={() => remove(w.token_id)}>Remove</button></div>)}</div>
    <button className="btn" onClick={() => { setDraft({ token_id: "", label: "", condition_id: "" }); setEditing(true); }}>+ Add watch</button>
    {editing && <form className="watch-editor" onSubmit={e => { e.preventDefault(); void save(); }}><div className="field-grid">
      <label>Outcome token<input required value={draft.token_id} onChange={e => setDraft({ ...draft, token_id: e.target.value })} /></label>
      <label>Label<input required value={draft.label} onChange={e => setDraft({ ...draft, label: e.target.value })} /></label>
      <label>Condition ID (for ending alert)<input value={draft.condition_id ?? ""} onChange={e => setDraft({ ...draft, condition_id: e.target.value || null })} /></label>
      {([["above", "Price at or above"], ["below", "Price at or below"], ["max_spread", "Spread at or above"], ["min_depth", "Liquidity below ($ per side)"], ["ending_within_hours", "Ending within (hours)"]] as const).map(([key,label]) =>
        <label key={key}>{label}<input type="number" min="0" step="0.001" value={draft[key] ?? ""} onChange={e => setDraft({ ...draft, [key]: e.target.value === "" ? null : Number(e.target.value) })} /></label>)}
    </div><div className="strategy-card-footer"><button className="btn btn-primary" disabled={busy}>Save watch</button><button type="button" className="btn" onClick={() => setEditing(false)}>Cancel editing</button></div></form>}
    {message && <p role="status">{message}</p>}{alerts.error && <p className="inline-error">{alerts.error}</p>}
    <h3 className="subsection-title">Recent alerts</h3>
    {alerts.data?.length === 0 && <p className="muted">Alerts will appear here when one of your saved thresholds is reached.</p>}
    <div className="bulk-order-list">{alerts.data?.slice(0, 30).map(a => <div className="bulk-order-row" key={a.id}><strong>{a.label} · {a.message}</strong><span>{new Date(a.created_at).toLocaleString()} · Price {a.price?.toFixed(4) ?? "Unavailable"}</span></div>)}</div>
  </section>;
}

function PerformancePanel() {
  const { data, error, refresh } = useResource<Performance>("performance", 30000);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [reference, setReference] = useState(() => `funding-${Date.now()}`);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0,16));
  async function record() {
    setBusy(true);
    try { await api.toolSend("cash-flows", { reference, amount: Number(amount), note, occurred_at: new Date(`${date}:00Z`).toISOString() }); refresh(); setMessage("Funding recorded separately from trading PnL."); setReference(`funding-${Date.now()}`); setAmount(""); }
    catch (e) { setMessage(String(e)); }
    finally { setBusy(false); }
  }
  return <section className="card"><div className="card-title">Performance and funding</div>
    {error && <p className="inline-error">{error}</p>}{data && <>
      <div className="field-grid">{[["Gross realized",data.gross_realized], ["Net realized",data.net_realized], ["Today’s net realized (UTC)",data.daily_net_realized],
        ["Estimated gross unrealized",data.gross_unrealized], ["Recorded trading fees",data.fees], ["Recorded net funding",data.net_recorded_funding]].map(([label,value]) =>
        <div key={String(label)}><span className="muted">{label}</span><p>{money(value as number | null)}</p></div>)}</div>
      {data.notes.map(note => <p className="muted" key={note}>{note}</p>)}
      <div className="table-wrap"><table><thead><tr><th>Submission source</th><th>Fills</th><th>Notional</th><th>Recorded fees</th></tr></thead>
        <tbody>{Object.entries(data.strategies).map(([name,row]) => <tr key={name}><td>{name}</td><td>{row.fills}</td><td>{money(row.notional)}</td><td>{money(row.fees)}</td></tr>)}</tbody></table></div>
      <div className="table-wrap"><table><thead><tr><th>Acquisition strategy</th><th>Cycles</th><th>Gross realized</th><th>Net realized</th></tr></thead>
        <tbody>{Object.entries(data.strategy_results).map(([name,row]) => <tr key={name}><td>{name}</td><td>{row.cycles}</td><td>{money(row.gross_realized)}</td><td>{money(row.net_realized)}</td></tr>)}</tbody></table></div>
      <details className="funding-editor"><summary>Record a deposit or withdrawal</summary><p className="muted">Record external deposits as positive and withdrawals as negative. This journal does not transfer money. UTC dates apply.</p>
      <form onSubmit={e => { e.preventDefault(); void record(); }}><div className="field-grid">
        <label>Reference<input required value={reference} onChange={e => setReference(e.target.value)} /></label>
        <label>Signed amount ($)<input required type="number" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} /></label>
        <label>Note<input required value={note} onChange={e => setNote(e.target.value)} /></label>
        <label>Date and time (UTC)<input required type="datetime-local" value={date} onChange={e => setDate(e.target.value)} /></label>
      </div><button className="btn" disabled={busy}>Record funding</button></form></details>
      <div className="bulk-order-list">{data.cash_flows.map(f => <div className="bulk-order-row" key={f.reference}>{f.note} · {money(f.amount)} · {new Date(f.occurred_at).toLocaleString()}</div>)}</div>
    </>}{message && <p role="status">{message}</p>}
  </section>;
}

export default function TradingTools({ section }: { section: "watchlist" | "performance" | "settings" }) {
  const diagnostics = useResource<Diagnostics>("diagnostics", 15000, section === "settings");
  return <>{section === "settings" && <RiskEditor />}{section === "watchlist" && <Watchlist />}{section === "performance" && <PerformancePanel />}
    {section === "settings" && <details className="card"><summary className="card-title">System status</summary>{diagnostics.error && <p className="inline-error">{diagnostics.error}</p>}
      {diagnostics.data && <><p>Account stream: {diagnostics.data.account_stream.replaceAll("_", " ")}</p>
        <p>Fill sync: {diagnostics.data.fill_sync.status} · Open orders: {diagnostics.data.open_orders} · Unresolved submissions: {diagnostics.data.unresolved_submissions}</p>
        <p className="muted">{diagnostics.data.read_retry_policy}</p><p className="muted">REST checks continue if streaming is unavailable. Account streaming requires matching server-side CLOB credentials.</p></>}
    </details>}</>;
}
