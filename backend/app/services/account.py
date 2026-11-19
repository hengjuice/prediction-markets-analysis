"""Account/balance summary helpers.

Ported from ``managed_team_bets.py``'s ``account_summary``.
"""

from __future__ import annotations

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError


async def account_summary(client: TradingDeskClient) -> dict:
    try:
        balance = await client.balance(asset_type="collateral")
        amount = balance.get("balance", "unknown")
        allowances = balance.get("allowances", {})
        enabled = sum(bool(value) for value in allowances.values()) if isinstance(allowances, dict) else 0
        total = len(allowances) if isinstance(allowances, dict) else 0
        return {
            "balance": float(amount),
            "allowances_enabled": enabled,
            "allowances_total": total,
            "available": True,
        }
    except (TradingDeskError, ValueError, TypeError):
        return {
            "balance": None,
            "allowances_enabled": None,
            "allowances_total": None,
            "available": False,
        }
