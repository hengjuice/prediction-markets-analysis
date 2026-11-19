"""Persisted, managed position *execution*: enter, exit, recover, reconcile.

Ported from the repo root's ``managed_team_bets.py``. The CLI/argparse/rich
console shell is stripped; state now lives in the SQLAlchemy ``Position``
table (via an ``AsyncSession``) instead of the original raw-sqlite3
``PositionStore``. ``enter_positions``/``recover_positions``/
``reconcile_positions`` are wired up by the Phase 2 background monitor task
and Phase 3 manual-action endpoints; only ``resolved_market_rows`` is called
by a Phase 1 read-only endpoint today.

Signal generation (which team/market/side to bet on) lives separately in
``team_signals.py`` — this module only acts on the ``Position`` candidates it
returns, mirroring the find/act split ``sports_scanner.py`` already has.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.base import session_factory
from app.db.models import Position as PositionRow
from app.monitor.resolution_sync import settlement_price
from app.services import market_parsing
from app.services.execution_accounting import closed_execution_rows, inventory_cycles, submission_orders
from app.services.fill_ledger import cached_fills, cached_history, history_status
from app.services.labels import resolve_market_label
from app.services.order_lock import serialized_order_update
from app.services.team_signals import Position

__all__ = [
    "Position",
    "conditional_shares",
    "enter_positions",
    "manual_exit",
    "recover_positions",
    "reconcile_positions",
    "resolved_market_rows",
    "closed_trade_rows",
]


async def conditional_shares(client: TradingDeskClient, token_id: str, refresh: bool = False) -> float:
    if refresh:
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    for attempt in range(4):
        result = await client.balance(asset_type="conditional", token_id=token_id)
        shares = market_parsing.number(result, "balance", "available", "amount")
        if shares > 0 or not refresh or attempt == 3:
            return shares
        await asyncio.sleep(1)
        await client.balance_sync(asset_type="conditional", token_id=token_id)
    return 0


async def _upsert_position(
    session: AsyncSession,
    position: Position,
    status: str = "OPEN",
    strategy: str = "managed_team_bets",
    protection: dict | None = None,
) -> None:
    existing = await session.scalar(select(PositionRow).where(PositionRow.token_id == position.token_id))
    if existing:
        if existing.status != "OPEN":
            existing.exit_request_id = None
            existing.opened_at = datetime.now(UTC)
        existing.team = position.team
        existing.question = position.question
        if existing.status == "OPEN":
            total = existing.shares + position.shares
            existing.entry_price = (
                existing.entry_price * existing.shares + position.entry_price * position.shares
            ) / total
            existing.shares = total
        else:
            existing.entry_price = position.entry_price
            existing.shares = position.shares
            existing.closed_at = existing.closed_reason = existing.exit_price = None
            existing.exit_price_source = None
            existing.stop_loss_enabled = True
            existing.take_profit_enabled = True
            existing.trailing_stop = None
            existing.trailing_high_water = None
        existing.entry_price_source = "estimate"
        existing.entry_fee_basis = None
        existing.status = status
        if position.condition_id:
            existing.condition_id = position.condition_id
        if position.close_by:
            existing.close_by = position.close_by
    else:
        existing = PositionRow(
            token_id=position.token_id,
            condition_id=position.condition_id or None,
            strategy=strategy,
            team=position.team,
            question=position.question,
            entry_price=position.entry_price,
            shares=position.shares,
            status=status,
            close_by=position.close_by,
        )
        session.add(existing)
    for name, value in (protection or {}).items():
        setattr(existing, name, value)
    if protection and "trailing_stop" in protection:
        existing.trailing_high_water = None
    await session.commit()


async def enter_positions(
    client: TradingDeskClient,
    session: AsyncSession,
    positions: list[Position],
    stake: float,
    strategy: str = "managed_team_bets",
    protection: dict | None = None,
) -> list[Position]:
    entered: list[Position] = []
    for position in positions:
        try:
            orderbook = await client.orderbook(position.token_id)
            if not orderbook.get("asks"):
                continue
        except TradingDeskError:
            continue
        try:
            previous_shares = await conditional_shares(client, position.token_id)
            await client.place_market_order(
                position.token_id,
                "buy",
                stake,
                order_type="FOK",
                client_order_id=f"managed-{position.token_id}-{int(stake * 100)}",
            )
            after_shares = await conditional_shares(client, position.token_id, refresh=True)
        except (TradingDeskError, ValueError, TypeError):
            continue
        position.shares = after_shares - previous_shares
        if position.shares <= 0:
            continue
        await _upsert_position(session, position, strategy=strategy, protection=protection)
        entered.append(position)
    return entered


@serialized_order_update
async def manual_exit(client: TradingDeskClient, session: AsyncSession, row: PositionRow) -> dict:
    """Sell an open position's full share count at market and mark it closed."""
    from app.db.models import PendingOrder
    from app.services.pending_orders import cancel_pending_order

    await session.refresh(row)
    resting = await session.scalar(
        select(PendingOrder).where(
            PendingOrder.position_id == row.id, PendingOrder.purpose == "exit", PendingOrder.status == "OPEN"
        )
    )
    if resting is not None:
        await cancel_pending_order(client, session, resting)
    if row.status != "OPEN" or row.shares <= 0:
        return {"already_closed": True}
    exit_price: float | None = None
    try:
        quote = await client.last_trade_price(row.token_id)
        exit_price = market_parsing.number(quote, "price", "last_trade_price", "last_price")
    except (TradingDeskError, ValueError):
        pass

    result = await client.place_market_order(
        row.token_id,
        "sell",
        row.shares,
        order_type="FOK",
        client_order_id=f"manual-exit-{row.token_id}-{int(datetime.now(UTC).timestamp())}",
    )
    row.status = "CLOSED_MANUAL"
    row.closed_at = datetime.now(UTC)
    row.closed_reason = "Manual exit"
    row.exit_price = exit_price
    row.exit_price_source = "estimate"
    await session.commit()
    return result


async def _cached_history(client, session=None):
    if session is not None:
        return await cached_history(client, session)
    async with session_factory() as own_session:
        return await cached_history(client, own_session)


async def recover_positions(client: TradingDeskClient, session=None) -> list[Position]:
    if session is None:
        async with session_factory() as own_session:
            return await recover_positions(client, own_session)
    coverage = await history_status(client, session)
    if not coverage["history_complete"]:
        return []
    from app.db.models import OrderSubmission, PendingOrder

    approved = set(await session.scalars(select(PendingOrder.clob_order_id).where(PendingOrder.purpose == "open")))
    linked = submission_orders((await session.scalars(select(OrderSubmission))).all())
    approved.update(
        order_id
        for order_id, info in linked.items()
        if str((info["request"].get("body") or {}).get("side", "")).lower() == "buy"
    )
    if not approved:
        return []
    fills = await cached_fills(client, session)
    recovered = []
    for cycle in inventory_cycles(fills):
        if cycle["quantity"] <= 0 or not cycle["basis_complete"] or cycle["time_ambiguous"]:
            continue
        buys = [fill for fill in cycle["fills"] if fill.side == "BUY"]
        if not buys or any(fill.order_id not in approved for fill in buys):
            continue
        shares = await conditional_shares(client, cycle["token_id"], refresh=True)
        if abs(float(cycle["quantity"]) - shares) > 0.0000005:
            continue
        label, question, _ = await resolve_market_label(client, cycle["condition_id"] or "", cycle["token_id"])
        recovered.append(
            Position(
                label,
                question,
                cycle["token_id"],
                float(cycle["cost"] / cycle["quantity"]),
                shares,
                cycle["condition_id"] or "",
            )
        )
    return recovered


async def reconcile_positions(client: TradingDeskClient, session: AsyncSession) -> list[Position]:
    positions: list[Position] = []
    history = await _cached_history(client, session)
    market_by_token = {
        str(trade.get("asset_id")): str(trade.get("market"))
        for trade in history.get("trades", [])
        if isinstance(trade, dict) and trade.get("asset_id") and trade.get("market")
    }
    open_rows = (await session.scalars(select(PositionRow).where(PositionRow.status == "OPEN"))).all()
    for row in open_rows:
        try:
            shares = await conditional_shares(client, row.token_id, refresh=True)
        except TradingDeskError:
            continue
        market_id = market_by_token.get(row.token_id) or row.condition_id
        if market_id and not row.condition_id:
            row.condition_id = market_id
        if market_id:
            try:
                detail = await client.market_detail(market_id)
            except TradingDeskError:
                continue
            payout = settlement_price(detail, row.token_id)
            if payout is not None:
                row.exit_price = payout
                row.exit_price_source = "resolution"
                row.status = "CLOSED_RESOLVED"
                row.closed_at = datetime.now(UTC)
                row.closed_reason = "Market resolved"
                await session.commit()
                continue
        if shares <= 0:
            row.status = "CLOSED_RESOLVED"
            row.closed_at = datetime.now(UTC)
            row.closed_reason = "Stale (no shares)"
            await session.commit()
            continue
        if row.question.startswith("Recovered from"):
            team, question, _ = await resolve_market_label(client, market_by_token.get(row.token_id, ""), row.token_id)
            row.team = team
            row.question = question
        if abs(row.shares - shares) > 0.0000005:
            # Wallet movements are not proof of an execution price/cost basis.
            row.entry_price_source = "estimate"
            row.entry_fee_basis = None
        row.shares = shares
        await session.commit()
        positions.append(Position(row.team, row.question, row.token_id, row.entry_price, row.shares))
    return positions


async def resolved_market_rows(client: TradingDeskClient, session=None) -> list[dict]:
    if session is None:
        async with session_factory() as own_session:
            return await resolved_market_rows(client, own_session)
    rows = await closed_execution_rows(client, session)
    return [
        dict(
            market=row["market"],
            outcome=row["outcome"],
            shares=f"{row['shares']:.4f}",
            entry=f"{row['entry']:.4f}",
            result=row["result"],
            pnl=f"{row['pnl']:+.4f}" if row["pnl"] is not None else "--",
        )
        for row in rows
        if row["close_type"] == "Resolved"
    ]


async def closed_trade_rows(client: TradingDeskClient, session: AsyncSession) -> list[dict[str, Any]]:
    return await closed_execution_rows(client, session)
