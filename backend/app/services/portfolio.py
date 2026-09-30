"""Portfolio value tracking: current totals plus PnL over lookback windows.

Relies on ``PortfolioSnapshot`` rows the monitor loop writes every cycle
(see ``monitor/loop.py``) — lookback PnL compares the latest snapshot to the
nearest snapshot at or before "now - window". Windows with no snapshot that
old yet (e.g. "30d" before this feature has been running 30 days) report
``available: False`` rather than a misleading number.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PortfolioSnapshot

LOOKBACKS: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}


def _delta(latest: PortfolioSnapshot, baseline: PortfolioSnapshot | None) -> dict:
    if baseline is None or latest.total_value is None or baseline.total_value is None:
        return {"absolute": None, "pct": None, "available": False}
    absolute = latest.total_value - baseline.total_value
    pct = (absolute / baseline.total_value) if baseline.total_value else None
    return {"absolute": absolute, "pct": pct, "available": True}


async def portfolio_summary(session: AsyncSession) -> dict:
    latest = await session.scalar(
        select(PortfolioSnapshot).order_by(PortfolioSnapshot.created_at.desc()).limit(1)
    )
    if latest is None:
        return {
            "cash_balance": None,
            "positions_value": 0.0,
            "total_value": None,
            "as_of": None,
            "lookbacks": {label: {"absolute": None, "pct": None, "available": False} for label in (*LOOKBACKS, "all")},
        }

    now = datetime.now(timezone.utc)
    lookbacks: dict[str, dict] = {}
    for label, delta in LOOKBACKS.items():
        cutoff = now - delta
        baseline = await session.scalar(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.created_at <= cutoff)
            .order_by(PortfolioSnapshot.created_at.desc())
            .limit(1)
        )
        lookbacks[label] = _delta(latest, baseline)

    earliest = await session.scalar(
        select(PortfolioSnapshot).order_by(PortfolioSnapshot.created_at.asc()).limit(1)
    )
    lookbacks["all"] = _delta(latest, earliest if earliest is not latest else None)

    return {
        "cash_balance": latest.cash_balance,
        "positions_value": latest.positions_value,
        "total_value": latest.total_value,
        "as_of": latest.created_at.isoformat(),
        "lookbacks": lookbacks,
    }
