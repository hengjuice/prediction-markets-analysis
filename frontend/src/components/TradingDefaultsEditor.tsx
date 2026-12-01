import { useState } from "react";
import type { StrategyConfigEntry } from "../api/client";

const FIELD_LABELS: Record<string, string> = {
  stake: "Default order amount ($)",
  stop_loss: "Default stop-loss (fraction, 0.2 = 20%)",
  take_profit: "Default take-profit (fraction, 0.5 = 50%)",
  poll_seconds: "Position monitor refresh (seconds)",
};

/**
 * Editable form for the trading defaults. Field values are initialised from
 * ``entry`` once; the parent keys this component on ``updated_at`` so a saved
 * change remounts it, while periodic refreshes don't discard unsaved edits.
 */
export default function TradingDefaultsEditor({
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
      <p className="muted">Pre-fills new order tickets and sets how often open positions are checked.</p>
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
