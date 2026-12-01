import type { RunLogEntry } from "../api/client";

export default function RunHistory({ runs }: { runs: RunLogEntry[] | null }) {
  if (runs === null) return <p className="muted">Loading…</p>;
  if (runs.length === 0) return <p className="muted">No runs logged yet.</p>;
  return (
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
  );
}
