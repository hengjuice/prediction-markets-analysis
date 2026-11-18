"""Portfolio value tracking: current totals plus PnL over lookback windows.

Relies on ``PortfolioSnapshot`` rows the monitor loop writes every cycle
(see ``monitor/loop.py``) — lookback PnL compares the latest snapshot to the
nearest snapshot at or before "latest snapshot - window". When a full window
is not recorded yet, return the change since the first valid snapshot and
mark it as partial so the UI can describe the shorter period accurately.
"""
from __future__ import annotations

from datetime import timedelta, timezone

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

    earliest = await session.scalar(
        select(PortfolioSnapshot)
        .where(PortfolioSnapshot.total_value.is_not(None))
        .order_by(PortfolioSnapshot.created_at.asc()).limit(1)
    )
    # Anchor the windows to the displayed valuation, including when the
    # monitor has stopped. SQLite returns timestamps without timezone info.
    as_of = latest.created_at
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    lookbacks: dict[str, dict] = {}
    for label, delta in LOOKBACKS.items():
        cutoff = as_of - delta
        baseline = await session.scalar(
            select(PortfolioSnapshot)
            .where(
                PortfolioSnapshot.created_at <= cutoff,
                PortfolioSnapshot.total_value.is_not(None),
            )
            .order_by(PortfolioSnapshot.created_at.desc())
            .limit(1)
        )
        partial = baseline is None
        baseline = baseline if baseline is not None else earliest
        baseline_time = baseline.created_at if baseline else None
        if baseline_time is not None and baseline_time.tzinfo is None:
            baseline_time = baseline_time.replace(tzinfo=timezone.utc)
        lookbacks[label] = {
            **_delta(latest, baseline),
            "partial": partial,
            "baseline_as_of": baseline_time.isoformat() if baseline_time else None,
        }

    lookbacks["all"] = _delta(latest, earliest)

    return {
        "cash_balance": latest.cash_balance,
        "positions_value": latest.positions_value,
        "total_value": latest.total_value,
        "as_of": as_of.isoformat(),
        "lookbacks": lookbacks,
    }
