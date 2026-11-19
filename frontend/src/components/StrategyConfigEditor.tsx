import { useState } from "react";
import type { StrategyConfigEntry } from "../api/client";

const FIELD_LABELS: Record<string, string> = {
  keyword: "Search term", max_bet: "Maximum bet ($)", bankroll_fraction: "Bankroll fraction", min_edge: "Minimum edge",
  kelly_fraction: "Kelly fraction", stake: "Entry amount ($)", max_total: "Maximum total allocation ($)",
  stop_loss: "Stop-loss fraction", take_profit: "Take-profit fraction", poll_seconds: "Refresh interval (seconds)",
};

/**
 * Editable form for one strategy's config. Field values are initialised from
 * ``entry`` once; the parent keys this component on ``updated_at`` so a saved
 * change remounts it, while periodic refreshes don't discard unsaved edits.
 */
export default function StrategyConfigEditor({
  entry,
  onSave,
}: {
  entry: StrategyConfigEntry;
  onSave: (config: Record<string, number | string>) => Promise<void>;
}) {
  const [values, setValues] = useState<Record<string, string>>(
    () => Object.fromEntries(Object.entries(entry.config).map(([k, v]) => [k, String(v)]))
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
            {FIELD_LABELS[key] ?? key}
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
