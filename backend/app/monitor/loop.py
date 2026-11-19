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
import logging
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import OrderSubmission, PendingOrder, PortfolioSnapshot, RunLog
from app.db.models import Position as PositionRow
from app.monitor.broadcaster import Broadcaster
from app.safety import live_trading_enabled
from app.services.account import account_summary
from app.services.advanced_order_rules import advance_trail, fixed_exit_reason, trailing_bid
from app.services.managed_positions import conditional_shares
from app.services.market_metadata import fetch_price_and_metadata
from app.services.order_lock import order_state_lock
from app.services.order_reconciliation import reconcile_open_orders
from app.services.pending_orders import cancel_pending_order, check_pending_orders
from app.services.submission_intents import execute_submission

DEFAULT_POLL_SECONDS = 5.0
# Upper bound on simultaneous price requests per cycle, so a large book of
# positions is priced quickly without flooding the Trading Desk API.
PRICE_FETCH_CONCURRENCY = 8
# After this many rejected fill-or-kill exits for one position, automatic
# exits switch to fill-and-kill: sell whatever the book can absorb now and
# retry the remainder next cycle, instead of retrying the full size forever.
FAK_AFTER_REJECTIONS = 3
DUST_SHARES = 0.0000005
CLOSED_STATUS = {
    "Stop-loss": "CLOSED_STOP",
    "Take-profit": "CLOSED_TARGET",
    "Time-exit": "CLOSED_TIME",
    "Trailing stop": "CLOSED_TRAILING",
}


class PollInterval:
    """A mutable box around the monitor loop's sleep interval.

    ``monitor_loop`` reads ``.seconds`` fresh on every cycle instead of
    closing over a fixed float, so ``MonitorManager.set_poll_seconds`` can
    change the running loop's cadence without restarting the background task
    (see the "poll_seconds" strategy-config field, wired live in
    ``api/strategies.py``).
    """

    __slots__ = ("seconds", "wake")

    def __init__(self, seconds: float = DEFAULT_POLL_SECONDS):
        self.seconds = seconds
        self.wake = asyncio.Event()


def _position_snapshot(
    row: PositionRow, current_price: float | None, status: str, metadata: dict | None = None
) -> dict:
    pnl = None
    pnl_pct = None
    if current_price is not None:
        pnl = (current_price - row.entry_price) * row.shares
        pnl_pct = current_price / row.entry_price - 1 if row.entry_price > 0 else None
    snapshot = {
        "id": row.id,
        "token_id": row.token_id,
        "strategy": row.strategy,
        "market": row.question,
        "team": row.team,
        "shares": row.shares,
        "entry_price": row.entry_price,
        "trailing_stop": row.trailing_stop,
        "trailing_high_water": row.trailing_high_water,
        "entry_price_source": row.entry_price_source,
        "exit_price_source": row.exit_price_source,
        "entry_fee_basis": row.entry_fee_basis,
        "pnl_basis": "gross_before_fees",
        "stop_loss_enabled": row.stop_loss_enabled,
        "take_profit_enabled": row.take_profit_enabled,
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


async def _fetch_price_and_metadata(client: TradingDeskClient, row: PositionRow) -> tuple[float | None, dict]:
    return await fetch_price_and_metadata(client, row.question, row.token_id, row.condition_id or "")


def _has_price_protection(row: PositionRow) -> bool:
    return bool(row.stop_loss_enabled or row.take_profit_enabled or row.trailing_stop is not None)


async def _position_quote(client: TradingDeskClient, row: PositionRow) -> tuple[float | None, dict, float | None]:
    """Fetch a position's display price and, when it has stop/target/trail
    protection, its live best bid.

    Protection triggers are evaluated against the best bid because that is
    what a market sell actually receives; the listing price can sit well
    above it when the spread is wide.
    """

    async def listing() -> tuple[float | None, dict]:
        try:
            return await _fetch_price_and_metadata(client, row)
        except (TradingDeskError, ValueError):
            return None, {}

    async def bid() -> float | None:
        return await trailing_bid(client, row.token_id) if _has_price_protection(row) else None

    (price, metadata), best_bid = await asyncio.gather(listing(), bid())
    return price, dict(metadata or {}), best_bid


async def _gather_limited(items, fetch, limit: int = PRICE_FETCH_CONCURRENCY) -> list:
    semaphore = asyncio.Semaphore(limit)

    async def one(item):
        async with semaphore:
            return await fetch(item)

    return await asyncio.gather(*(one(item) for item in items))


async def _exit_rejections(session: AsyncSession, row: PositionRow) -> int:
    """Rejected automatic exits for this position since it was (re)opened."""
    query = (
        select(func.count())
        .select_from(OrderSubmission)
        .where(OrderSubmission.operation == f"auto_exit:{row.id}", OrderSubmission.status == "REJECTED")
    )
    if row.opened_at is not None:
        query = query.where(OrderSubmission.created_at >= row.opened_at)
    return int(await session.scalar(query) or 0)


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


async def run_monitor_cycle(client: TradingDeskClient, session: AsyncSession, broadcaster: Broadcaster) -> None:
    order_sync_error = None
    try:
        await reconcile_open_orders(client, session)
    except Exception:
        await session.rollback()
        logging.getLogger(__name__).exception("Exchange order reconciliation failed")
        order_sync_error = "Exchange order sync failed; showing previously known orders. Retrying automatically."
    await check_pending_orders(client, session)

    open_rows = (
        await session.scalars(
            select(PositionRow).where(PositionRow.status == "OPEN").order_by(PositionRow.opened_at.desc())
        )
    ).all()
    snapshots: list[dict] = []
    positions_value = 0.0
    # Price every position up front, concurrently, so exit decisions don't
    # wait behind one-at-a-time requests for every other position.
    quotes = await _gather_limited(open_rows, lambda row: _position_quote(client, row))

    for row, (current_price, metadata, bid) in zip(open_rows, quotes, strict=True):
        close_by = row.close_by
        if close_by is not None and close_by.tzinfo is None:
            close_by = close_by.replace(tzinfo=UTC)
        time_triggered = close_by is not None and datetime.now(UTC) >= close_by

        trail_triggered = False
        if row.trailing_stop is not None:
            async with order_state_lock:
                await session.refresh(row)
                if row.status != "OPEN":
                    continue
                peak_before = row.trailing_high_water
                trail_triggered = advance_trail(row, bid)
                if peak_before != row.trailing_high_water:
                    await session.commit()
        if bid is not None:
            current_price = bid
            metadata["best_bid"] = bid
            metadata["price_basis"] = "best_bid"

        if current_price is None and not time_triggered and not trail_triggered:
            snapshots.append(_position_snapshot(row, None, "Price unavailable"))
            continue

        priced_shares = row.shares
        price_triggered = False
        if current_price is not None:
            positions_value += current_price * row.shares
            price_triggered = fixed_exit_reason(row, current_price) is not None

        if not price_triggered and not time_triggered and not trail_triggered:
            snapshots.append(_position_snapshot(row, current_price, "Open", metadata))
            continue

        if trail_triggered:
            reason = "Trailing stop"
        elif price_triggered:
            reason = fixed_exit_reason(row, current_price)
        else:
            reason = "Time-exit"

        if not live_trading_enabled():
            snapshots.append(_position_snapshot(row, current_price, "Exit paused (live trading disabled)", metadata))
            continue

        async with order_state_lock:
            await session.refresh(row)
            if current_price is not None:
                positions_value += current_price * (row.shares - priced_shares)
            if row.status != "OPEN" or row.shares <= 0:
                if current_price is not None:
                    positions_value -= current_price * row.shares
                continue
            # Confirmed accounting may have corrected the entry cost while
            # the market-price request was in flight. Recheck the trigger.
            time_triggered = row.close_by is not None and datetime.now(UTC) >= (
                row.close_by.replace(tzinfo=UTC) if row.close_by.tzinfo is None else row.close_by
            )
            price_triggered = False
            price_triggered = fixed_exit_reason(row, current_price) is not None
            trail_triggered = (
                row.trailing_stop is not None
                and bid is not None
                and row.trailing_high_water is not None
                and bid <= row.trailing_high_water * (1 - row.trailing_stop)
            )
            if not price_triggered and not time_triggered and not trail_triggered:
                snapshots.append(_position_snapshot(row, current_price, "Open", metadata))
                continue
            reason = (
                "Trailing stop"
                if trail_triggered
                else (fixed_exit_reason(row, current_price) if price_triggered else "Time-exit")
            )
            previous = await session.get(OrderSubmission, row.exit_request_id) if row.exit_request_id else None
            if row.exit_request_id is None or (previous is not None and previous.status == "REJECTED"):
                row.exit_request_id = str(uuid4())
                await session.commit()
                previous = None
            rejections = await _exit_rejections(session, row)
            if previous is not None:
                payload = previous.request_json
            else:
                payload = {
                    "token_id": row.token_id,
                    "side": "sell",
                    "question": row.question,
                    "shares": row.shares,
                    "reason": reason,
                    "order_type": "FAK" if rejections >= FAK_AFTER_REJECTIONS else "FOK",
                }
            order_type = payload.get("order_type", "FOK")
            shares_before_exit = row.shares

            async def exit_callback(guarded, row=row, price=current_price, reason=reason, order_type=order_type):
                return await _execute_auto_exit(guarded, session, row, price, reason, order_type)

            try:
                outcome = await execute_submission(
                    session, client, row.exit_request_id, f"auto_exit:{row.id}", payload, exit_callback
                )
            except HTTPException as error:
                await session.refresh(row)
                rejections += 1
                logging.getLogger(__name__).warning(
                    "Automatic %s exit for position %s rejected (%s so far): %s",
                    order_type,
                    row.id,
                    rejections,
                    error.detail,
                )
                status = (
                    f"Exit rejected ({rejections}x); next attempt sells available liquidity"
                    if rejections >= FAK_AFTER_REJECTIONS
                    else f"Exit rejected ({rejections}x); retrying"
                )
                snapshots.append(_position_snapshot(row, current_price, status, metadata))
                continue
            await session.refresh(row)
            if current_price is not None:
                positions_value += current_price * (row.shares - shares_before_exit)
            if isinstance(outcome, JSONResponse):
                snapshots.append(_position_snapshot(row, current_price, "Exit status needs verification", metadata))
                continue
            if row.status != "OPEN":
                snapshots.append(_position_snapshot(row, current_price, row.closed_reason or "Closed", metadata))
                if current_price is not None:
                    positions_value -= current_price * row.shares
            else:
                snapshots.append(
                    _position_snapshot(row, current_price, "Partially exited; selling remainder", metadata)
                )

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

    async def order_quote(order: PendingOrder) -> tuple[float | None, dict]:
        try:
            return await fetch_price_and_metadata(client, order.question, order.token_id, order.condition_id or "")
        except (TradingDeskError, ValueError):
            return None, {}

    order_quotes = await _gather_limited(pending_rows, order_quote)
    pending_snapshots: list[dict] = []
    for order, (current_price, metadata) in zip(pending_rows, order_quotes, strict=True):
        snapshot = {
            "id": order.id,
            "token_id": order.token_id,
            "condition_id": order.condition_id,
            "side": order.side,
            "price": order.price,
            "size": order.size,
            "trailing_stop": order.trailing_stop,
            "time_in_force": order.time_in_force,
            "expiration": order.expiration,
            "updated_at": order.updated_at.isoformat() if order.updated_at else None,
            "filled_size": order.filled_size,
            "confirmed_size": order.confirmed_size,
            "average_fill_price": order.average_fill_price,
            "confirmed_fees": order.confirmed_fees,
            "purpose": order.purpose,
            "question": order.question,
            "outcome": order.outcome,
            "position_id": order.position_id,
            "status": order.status,
            "stop_loss_enabled": order.stop_loss_enabled,
            "take_profit_enabled": order.take_profit_enabled,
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
            "updated_at": datetime.now(UTC).isoformat(),
            "positions": snapshots,
            "account": account,
            "portfolio": {"positions_value": positions_value},
            "pending_orders": pending_snapshots,
            "order_sync_error": order_sync_error,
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
            logging.getLogger(__name__).exception("Position monitor cycle failed; retrying")
            # A single bad cycle (e.g. transient API failure) shouldn't kill
            # the long-running loop; the next cycle will retry naturally.
            pass
        try:
            await asyncio.wait_for(poll_interval.wake.wait(), timeout=poll_interval.seconds)
        except TimeoutError:
            pass
        poll_interval.wake.clear()


async def _execute_auto_exit(client, session, row, current_price, reason, order_type="FOK"):
    """Sell the position at market. FOK sells everything or nothing; FAK
    (used after repeated FOK rejections) sells what the book absorbs and
    leaves the remainder open for the next cycle."""
    await cancel_resting_exit(client, session, row)
    await session.refresh(row)
    if row.status != "OPEN" or row.shares <= 0:
        return {"already_closed": True}
    shares = row.shares
    if order_type == "FAK":
        # Never ask to sell more than the wallet holds, and measure the fill
        # from the balance change because the response has no matched size.
        held = await conditional_shares(client, row.token_id, refresh=True)
        amount = min(shares, held)
        if amount <= DUST_SHARES:
            raise TradingDeskError(422, "No shares available to sell for this position")
        await client.place_market_order(row.token_id, "sell", amount, order_type="FAK")
        remaining_held = await conditional_shares(client, row.token_id, refresh=True)
        sold = min(amount, max(0.0, held - remaining_held))
    else:
        await client.place_market_order(row.token_id, "sell", shares, order_type="FOK")
        sold = shares
    remaining = shares - sold
    if remaining > DUST_SHARES:
        if row.entry_fee_basis is not None:
            row.entry_fee_basis *= remaining / shares
        row.shares = remaining
        # A completed submission is never resent, so the next attempt for
        # the remainder needs a fresh identity.
        row.exit_request_id = None
        session.add(
            RunLog(
                strategy_key=row.strategy,
                action="auto_exit_partial",
                payload_json={
                    "position_id": row.id,
                    "token_id": row.token_id,
                    "reason": reason,
                    "order_type": order_type,
                },
                result_json={"exit_price": current_price, "shares_sold": sold, "shares_remaining": remaining},
                live=True,
            )
        )
        await session.commit()
        return {"partial": True, "shares_sold": sold, "shares_remaining": remaining}
    row.status = CLOSED_STATUS[reason]
    row.closed_at = datetime.now(UTC)
    row.closed_reason = reason
    row.exit_price = current_price
    row.exit_price_source = "estimate"
    session.add(
        RunLog(
            strategy_key=row.strategy,
            action="auto_exit",
            payload_json={"position_id": row.id, "token_id": row.token_id, "reason": reason, "order_type": order_type},
            result_json={"exit_price": current_price, "shares": row.shares},
            live=True,
        )
    )
    await session.commit()
    return {"closed": True}
