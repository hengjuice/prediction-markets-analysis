"""The recurring position-monitoring cycle.

Adapted from ``managed_team_bets.py``'s ``monitor_positions()``: instead of
rendering a ``rich.Live`` terminal table, each cycle's snapshot is broadcast
over WebSocket, and stop-loss/take-profit thresholds are read per-position
from the database (``Position.stop_loss`` / ``Position.take_profit``) rather
than a single CLI-wide flag, so a future manual "adjust risk" endpoint can
change them without restarting the loop.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import PendingOrder, PortfolioSnapshot
from app.db.models import Position as PositionRow
from app.db.models import RunLog
from app.monitor.broadcaster import Broadcaster
from app.services import market_parsing
from app.services.account import account_summary
from app.services.market_metadata import fetch_price_and_metadata
from app.services.pending_orders import cancel_pending_order, check_pending_orders

DEFAULT_POLL_SECONDS = 5.0


class PollInterval:
    """A mutable box around the monitor loop's sleep interval.

    ``monitor_loop`` reads ``.seconds`` fresh on every cycle instead of
    closing over a fixed float, so ``MonitorManager.set_poll_seconds`` can
    change the running loop's cadence without restarting the background task
    (see the "poll_seconds" strategy-config field, wired live in
    ``api/strategies.py``).
    """

    __slots__ = ("seconds",)

    def __init__(self, seconds: float = DEFAULT_POLL_SECONDS):
        self.seconds = seconds


def _position_snapshot(
    row: PositionRow, current_price: float | None, status: str, metadata: dict | None = None
) -> dict:
    pnl = None
    pnl_pct = None
    if current_price is not None:
        pnl = (current_price - row.entry_price) * row.shares
        pnl_pct = current_price / row.entry_price - 1
    snapshot = {
        "id": row.id,
        "token_id": row.token_id,
        "strategy": row.strategy,
        "market": row.question,
        "team": row.team,
        "shares": row.shares,
        "entry_price": row.entry_price,
        "stop_loss": row.stop_loss,
        "take_profit": row.take_profit,
        "close_by": row.close_by.isoformat() if row.close_by else None,
        "opened_at": row.opened_at.isoformat() if row.opened_at else None,
        "current_price": current_price,
        "pnl": pnl,
        "pnl_pct": pnl_pct,
        "status": status,
    }
    snapshot.update(metadata or {})
    return snapshot


async def _fetch_price_and_metadata(
    client: TradingDeskClient, row: PositionRow
) -> tuple[float | None, dict]:
    return await fetch_price_and_metadata(client, row.question, row.token_id, row.condition_id or "")


async def cancel_resting_exit(client: TradingDeskClient, session: AsyncSession, row: PositionRow) -> None:
    """Cancel this position's resting limit-exit order (if any) before the
    monitor fires its own market exit.

    A ``PendingOrder`` with ``purpose="exit"`` can be resting on the book at
    the same time the auto SL/TP/time trigger below fires (e.g. a user placed
    a manual take-profit limit, then price gapped through the stop-loss
    first). Without this, both a resting sell and a market sell could target
    the same shares — the second one either fails on insufficient balance or,
    worse, races it. Whichever exit condition fires first here wins outright
    by cancelling the other leg, so at most one exit order is ever in flight.
    """
    order = await session.scalar(
        select(PendingOrder).where(
            PendingOrder.position_id == row.id,
            PendingOrder.purpose == "exit",
            PendingOrder.status == "OPEN",
        )
    )
    if order is not None:
        await cancel_pending_order(client, session, order)


async def run_monitor_cycle(
    client: TradingDeskClient, session: AsyncSession, broadcaster: Broadcaster
) -> None:
    await check_pending_orders(client, session)

    open_rows = (
        await session.scalars(
            select(PositionRow).where(PositionRow.status == "OPEN").order_by(PositionRow.opened_at.desc())
        )
    ).all()
    snapshots: list[dict] = []
    positions_value = 0.0

    for row in open_rows:
        time_triggered = row.close_by is not None and datetime.now(timezone.utc) >= row.close_by

        try:
            current_price, metadata = await _fetch_price_and_metadata(client, row)
        except (TradingDeskError, ValueError):
            current_price, metadata = None, {}

        if current_price is None and not time_triggered:
            snapshots.append(_position_snapshot(row, None, "Price unavailable"))
            continue

        price_triggered = False
        if current_price is not None:
            positions_value += current_price * row.shares
            change = current_price / row.entry_price - 1
            profit_target = min(row.take_profit, (1 / row.entry_price) - 1)
            price_triggered = change <= -row.stop_loss or change >= profit_target

        if not price_triggered and not time_triggered:
            snapshots.append(_position_snapshot(row, current_price, "Open", metadata))
            continue

        if price_triggered:
            reason = "Stop-loss" if change <= -row.stop_loss else "Take-profit"
        else:
            reason = "Time-exit"

        await cancel_resting_exit(client, session, row)
        try:
            await client.place_market_order(
                row.token_id,
                "sell",
                row.shares,
                order_type="FOK",
                client_order_id=f"exit-{row.token_id}-{int(datetime.now(timezone.utc).timestamp())}",
            )
        except TradingDeskError:
            snapshots.append(_position_snapshot(row, current_price, "Exit retry", metadata))
            continue

        row.status = {"Stop-loss": "CLOSED_STOP", "Take-profit": "CLOSED_TARGET", "Time-exit": "CLOSED_TIME"}[reason]
        row.closed_at = datetime.now(timezone.utc)
        row.closed_reason = reason
        row.exit_price = current_price
        session.add(
            RunLog(
                strategy_key=row.strategy,
                action="auto_exit",
                payload_json={"position_id": row.id, "token_id": row.token_id, "reason": reason},
                result_json={"exit_price": current_price, "shares": row.shares},
                live=True,
            )
        )
        await session.commit()
        snapshots.append(_position_snapshot(row, current_price, reason, metadata))
        if current_price is not None:
            positions_value -= current_price * row.shares  # just closed, no longer held

    account = await account_summary(client)
    session.add(
        PortfolioSnapshot(
            cash_balance=account.get("balance"),
            positions_value=positions_value,
            total_value=(account["balance"] + positions_value) if account.get("balance") is not None else None,
        )
    )
    await session.commit()

    pending_rows = (
        await session.scalars(
            select(PendingOrder).where(PendingOrder.status == "OPEN").order_by(PendingOrder.created_at.desc())
        )
    ).all()
    pending_snapshots: list[dict] = []
    for order in pending_rows:
        try:
            current_price, metadata = await fetch_price_and_metadata(
                client, order.question, order.token_id, order.condition_id or ""
            )
        except (TradingDeskError, ValueError):
            current_price, metadata = None, {}
        snapshot = {
            "id": order.id,
            "token_id": order.token_id,
            "condition_id": order.condition_id,
            "side": order.side,
            "price": order.price,
            "size": order.size,
            "purpose": order.purpose,
            "question": order.question,
            "outcome": order.outcome,
            "position_id": order.position_id,
            "status": order.status,
            "stop_loss": order.stop_loss,
            "take_profit": order.take_profit,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "current_price": current_price,
        }
        snapshot.update(metadata or {})
        pending_snapshots.append(snapshot)

    await broadcaster.broadcast(
        {
            "type": "snapshot",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "positions": snapshots,
            "account": account,
            "portfolio": {"positions_value": positions_value},
            "pending_orders": pending_snapshots,
        }
    )


async def monitor_loop(
    client: TradingDeskClient,
    session_factory: async_sessionmaker[AsyncSession],
    broadcaster: Broadcaster,
    poll_interval: PollInterval | float = DEFAULT_POLL_SECONDS,
) -> None:
    if not isinstance(poll_interval, PollInterval):
        poll_interval = PollInterval(poll_interval)
    while True:
        try:
            async with session_factory() as session:
                await run_monitor_cycle(client, session, broadcaster)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A single bad cycle (e.g. transient API failure) shouldn't kill
            # the long-running loop; the next cycle will retry naturally.
            pass
        await asyncio.sleep(poll_interval.seconds)
