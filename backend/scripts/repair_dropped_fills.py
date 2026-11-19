"""One-off repair for positions dropped by the check_pending_orders bug
(see app/services/pending_orders.py's fixed "existing.status" branch): a
limit "open" order that filled while an older, already-closed Position row
still occupied that token_id was silently discarded instead of reviving the
row. Two tokens were affected; this reconstructs their correct state from
the actual fills (cross-checked against on-chain conditional balances) and
revives the existing rows in place, matching what the fixed code now does
automatically going forward.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from app.db.base import session_factory
from app.db.models import Position as PositionRow

REPAIRS = [
    {
        "position_id": 12,
        "entry_price": 0.2,
        "shares": 14.0,
        "stop_loss": 0.05,
        "take_profit": 1.0,
        "opened_at": datetime(2026, 9, 15, 16, 44, 45, tzinfo=UTC),
    },
    {
        "position_id": 13,
        "entry_price": 0.56,
        "shares": 7.0,
        "stop_loss": 0.99,
        "take_profit": 1.0,
        "opened_at": datetime(2026, 9, 15, 17, 15, 54, tzinfo=UTC),
    },
]


async def main() -> None:
    async with session_factory() as session:
        for repair in REPAIRS:
            row = await session.get(PositionRow, repair["position_id"])
            if row is None:
                print(f"position {repair['position_id']} not found, skipping")
                continue
            print(
                f"reviving position {row.id} ({row.token_id[:16]}...): "
                f"was status={row.status} entry={row.entry_price} shares={row.shares}"
            )
            row.entry_price = repair["entry_price"]
            row.shares = repair["shares"]
            row.stop_loss = repair["stop_loss"]
            row.take_profit = repair["take_profit"]
            row.status = "OPEN"
            row.opened_at = repair["opened_at"]
            row.closed_at = None
            row.closed_reason = None
            row.exit_price = None
        await session.commit()

        for repair in REPAIRS:
            row = await session.get(PositionRow, repair["position_id"])
            print(
                f"now: position {row.id} status={row.status} entry={row.entry_price} shares={row.shares} "
                f"stop_loss={row.stop_loss} take_profit={row.take_profit}"
            )


if __name__ == "__main__":
    asyncio.run(main())
