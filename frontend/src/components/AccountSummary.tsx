import type { Portfolio } from "../api/client";
import type { LiveAccount } from "../hooks/usePositionsSocket";

const LOOKBACK_LABELS: Record<string, string> = { "1h": "1H", "24h": "24H", "7d": "7D", "30d": "30D", all: "All" };

export function AccountCard({ account }: { account: LiveAccount | null }) {
  return (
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
  );
}

export function PortfolioCard({ portfolio }: { portfolio: Portfolio | null }) {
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
