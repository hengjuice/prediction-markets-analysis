import { useEffect, useState } from "react";
import { api, type SubmissionStatus } from "../api/client";

const LABELS = { CHECKING: "Checking", SUBMITTING: "Submitting", ACCEPTED: "Confirming",
  UNCERTAIN: "Needs review", COMPLETED: "Submitted", REJECTED: "Rejected" };

export default function SubmissionStatusPanel({ onResolved, compact = false }: { onResolved: (ids: string[]) => void; compact?: boolean }) {
  const [rows, setRows] = useState<SubmissionStatus[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState<string | null>(null);
  const [observations, setObservations] = useState<Record<string, string>>({});
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      try {
        const server = await api.submissions();
        const known = new Set(server.map((row) => row.request_id));
        const missing = api.savedSubmissionReferences().filter((row) => !known.has(row.request_id));
        const saved = await Promise.all(missing.map((row) => api.submission(row.request_id).catch(() => row)));
        const result = [...saved, ...server];
        if (!cancelled) {
          setRows(result); setError(null);
          onResolved(result.filter((row) => ["COMPLETED", "REJECTED"].includes(row.status)).map((row) => row.request_id));
        }
      } catch {
        if (!cancelled) {
          setError("Submission status is unavailable. Saved references are retained; do not repeat uncertain orders.");
          setRows((old) => {
            const known = new Set(old.map((row) => row.request_id));
            return [...api.savedSubmissionReferences().filter((row) => !known.has(row.request_id)), ...old];
          });
        }
      } finally { if (!cancelled) timer = setTimeout(refresh, 5000); }
    }
    void refresh();
    return () => { cancelled = true; if (timer !== undefined) clearTimeout(timer); };
  }, [onResolved]);
  async function check(id: string) {
    setChecking(id);
    try {
      const row = await api.submission(id);
      setRows((old) => old.map((entry) => entry.request_id === id ? row : entry));
      setObservations((old) => ({ ...old, [id]: row.exchange_status ? `Exchange status: ${row.exchange_status}` : row.message }));
      if (["COMPLETED", "REJECTED"].includes(row.status)) onResolved([id]);
    } catch {
      setObservations((old) => ({ ...old, [id]: "Status could not be checked. No order was resent." }));
    } finally { setChecking(null); }
  }
  const visibleRows = compact ? rows.filter(row => !["COMPLETED", "REJECTED"].includes(row.status)) : rows;
  if (visibleRows.length === 0 && !error) return null;
  return <div className="card">
    <div className="card-title">{compact ? "Orders need attention" : "Order submissions"}</div>
    <p className="muted">Submission status is separate from fill status. Checking a reference never sends or retries an exchange order.</p>
    {error && <p className="inline-error">{error}</p>}
    <div className="bulk-order-list">{visibleRows.map((row) => <div className="bulk-order-row" key={row.request_id}>
      <strong>{LABELS[row.status]} · {row.question ?? row.operation}{row.side ? ` · ${row.side}` : ""}</strong>
      <span>Reference: {row.request_id}</span>
      <span>{row.message}</span>
      {row.error && <span className="inline-error">{row.error}</span>}
      {observations[row.request_id] && <span>{observations[row.request_id]}</span>}
      {!["COMPLETED", "REJECTED"].includes(row.status) && <button className="btn btn-small" disabled={checking !== null}
        onClick={() => check(row.request_id)}>{checking === row.request_id ? "Checking…" : "Check status"}</button>}
    </div>)}</div>
  </div>;
}
