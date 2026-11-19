"""Limit-order placement and lifecycle tracking.

A GTC limit order can sit unfilled on the book indefinitely — unlike a market
(FOK) order, placing one does not mean a ``Position`` exists yet. We track it
as a ``PendingOrder`` until the monitor loop (see ``check_pending_orders``)
observes it filled or cancelled.

NOTE on ``get_order()`` field names: the Trading Desk API docs don't spell out
the exact shape of a live order status response (unlike ``place_limit_order``/
``cancel_order``, whose response fields were confirmed from the Postman
collection's test scripts: ``clob_order_id``, ``replayed``, ``canceled``).
Parsing here is deliberately tolerant of several plausible field-name
variants (common to Polymarket-CLOB-style APIs) — verify against one real
order's response the first time this runs live and adjust the candidate keys
in ``_order_fill_status`` if they don't match.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import PendingOrder, RunLog
from app.db.models import Position as PositionRow
from app.safety import assert_live_enabled
from app.services import market_parsing
from app.services.order_lock import serialized_order_update
from app.services.order_rules import validate_order


@serialized_order_update
async def place_open_limit_order(
    client: TradingDeskClient,
    session: AsyncSession,
    *,
    token_id: str,
    condition_id: str,
    question: str,
    outcome: str,
    price: float,
    size: float,
    stop_loss: float | None,
    take_profit: float | None,
    stop_loss_enabled: bool = True,
    take_profit_enabled: bool = True,
    strategy: str = "managed_manual",
    trailing_stop: float | None = None,
    time_in_force: str = "GTC",
    expiration: int | None = None,
) -> PendingOrder:
    response = await client.place_limit_order(
        token_id,
        "buy",
        price,
        size,
        order_type=time_in_force,
        condition_id=condition_id,
        **({"expiration": expiration} if expiration is not None else {}),
    )
    clob_order_id = str(response.get("clob_order_id"))
    order = PendingOrder(
        clob_order_id=clob_order_id,
        token_id=token_id,
        condition_id=condition_id,
        side="buy",
        price=price,
        size=size,
        purpose="open",
        question=question,
        outcome=outcome,
        stop_loss_enabled=stop_loss_enabled,
        take_profit_enabled=take_profit_enabled,
        stop_loss=stop_loss,
        take_profit=take_profit,
        trailing_stop=trailing_stop,
        time_in_force=time_in_force,
        expiration=expiration,
        strategy=strategy,
    )
    session.add(order)
    session.add(
        RunLog(
            strategy_key=strategy,
            action="place_limit_open",
            payload_json={"token_id": token_id, "price": price, "size": size},
            result_json=response if isinstance(response, dict) else {"raw": str(response)},
            live=True,
        )
    )
    await session.commit()
    return order


@serialized_order_update
async def place_exit_limit_order(
    client: TradingDeskClient,
    session: AsyncSession,
    position: PositionRow,
    price: float,
    *,
    time_in_force="GTC",
    expiration=None,
) -> PendingOrder:
    """Rest a GTC sell for this position. Only one resting exit may be open
    at a time — otherwise it can race the monitor loop's own threshold-
    triggered market exit (see ``cancel_resting_exit`` in ``monitor/loop.py``)
    and end up trying to sell the same shares twice.
    """
    await session.refresh(position)
    if position.status != "OPEN" or position.shares <= 0:
        raise ValueError("position is no longer open")
    existing_exit = await session.scalar(
        select(PendingOrder).where(
            PendingOrder.position_id == position.id,
            PendingOrder.purpose == "exit",
            PendingOrder.status == "OPEN",
        )
    )
    if existing_exit is not None:
        raise ValueError(f"position {position.id} already has an open exit order ({existing_exit.clob_order_id})")
    response = await client.place_limit_order(
        position.token_id,
        "sell",
        price,
        position.shares,
        order_type=time_in_force,
        condition_id=position.condition_id,
        **({"expiration": expiration} if expiration is not None else {}),
    )
    clob_order_id = str(response.get("clob_order_id"))
    order = PendingOrder(
        clob_order_id=clob_order_id,
        token_id=position.token_id,
        condition_id=position.condition_id,
        side="sell",
        price=price,
        size=position.shares,
        purpose="exit",
        time_in_force=time_in_force,
        expiration=expiration,
        question=position.question,
        outcome="",
        position_id=position.id,
        strategy=position.strategy,
    )
    session.add(order)
    session.add(
        RunLog(
            strategy_key=position.strategy,
            action="place_limit_exit",
            payload_json={"position_id": position.id, "token_id": position.token_id, "price": price},
            result_json=response if isinstance(response, dict) else {"raw": str(response)},
            live=True,
        )
    )
    await session.commit()
    return order


async def cancel_pending_order(client: TradingDeskClient, session: AsyncSession, order: PendingOrder) -> None:
    result = None
    try:
        result = await client.cancel_order(order.clob_order_id)
    except TradingDeskError as error:
        if error.status_code != 404:
            raise
    # A fill can race cancellation. Reconcile the last matched quantity
    # before a replacement or automatic exit can reuse those shares.
    response = await client.get_order(order.clob_order_id)
    if not isinstance(response, dict):
        raise TradingDeskError(502, "Cancellation fill state is unknown; verify the order before retrying")
    filled, cancelled, matched = _order_fill_status(response, order.size)
    acknowledged = result.get("canceled", result.get("cancelled")) if isinstance(result, dict) else None
    if acknowledged is True or (isinstance(acknowledged, list) and order.clob_order_id in acknowledged):
        cancelled = True
    if not filled and not cancelled:
        raise TradingDeskError(409, "Exchange has not confirmed this order was cancelled")
    await apply_order_fill(session, order, filled, cancelled, matched)


@serialized_order_update
async def edit_pending_order(
    client: TradingDeskClient,
    session: AsyncSession,
    order: PendingOrder,
    *,
    price: float | None = None,
    size: float | None = None,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    trailing_stop: float | None = None,
    update_trailing: bool = False,
    stop_loss_enabled: bool | None = None,
    take_profit_enabled: bool | None = None,
    time_in_force: str | None = None,
    expiration: int | None = None,
) -> PendingOrder:
    """Change a resting order's price, size, and/or its stop-loss/take-profit.

    ``stop_loss``/``take_profit`` are metadata we attach to an "open"-purpose
    order for when it fills (see ``check_pending_orders``) — they aren't part
    of the signed exchange order, so changing only those is a plain DB update
    with no exchange round-trip.

    ``price``/``size`` *are* part of the signed order, and the Trading Desk
    API (and the underlying Polymarket CLOB) has no in-place amend for them —
    a GTC order's price/size is fixed once signed. Changing either is
    cancel-then-replace: cancel the original, place a fresh order with the
    new terms, and record it as a new ``PendingOrder`` row (a new
    ``clob_order_id``) rather than mutating this one in place, so history
    (``RunLog``) shows what actually happened on the exchange. Any
    stop_loss/take_profit change requested alongside carries over onto that
    replacement row.
    """
    await session.refresh(order)
    if order.status != "OPEN":
        raise ValueError(f"order {order.id} is not open (status={order.status})")
    if (
        price is None
        and size is None
        and stop_loss is None
        and take_profit is None
        and not update_trailing
        and time_in_force is None
        and expiration is None
        and stop_loss_enabled is None
        and take_profit_enabled is None
    ):
        raise ValueError("provide at least one of price, size, stop_loss, take_profit")

    if price is None and size is None and time_in_force is None and expiration is None:
        if stop_loss_enabled is not None:
            order.stop_loss_enabled = stop_loss_enabled
        if take_profit_enabled is not None:
            order.take_profit_enabled = take_profit_enabled
        if update_trailing:
            order.trailing_stop = trailing_stop
        if stop_loss is not None:
            order.stop_loss = stop_loss
        if take_profit is not None:
            order.take_profit = take_profit
        await session.commit()
        return order

    new_price = price if price is not None else order.price
    new_size = size if size is not None else max(0, order.size - (order.filled_size or 0))
    new_stop_loss = stop_loss if stop_loss is not None else order.stop_loss
    new_take_profit = take_profit if take_profit is not None else order.take_profit

    new_duration = time_in_force or order.time_in_force or "GTC"
    new_expiration = (expiration if expiration is not None else order.expiration) if new_duration == "GTD" else None
    from app.services.advanced_order_rules import validate_duration

    validate_duration(new_duration, new_expiration)
    assert_live_enabled()
    # Invalid replacement terms must leave the existing resting order intact.
    await validate_order(client, order.token_id, order.condition_id, new_price, new_size)
    if order.side == "sell":
        from app.services.order_submission import sell_holdings

        holdings = await sell_holdings(client, order.token_id)
        own_remaining = max(0, order.size - (order.filled_size or 0))
        if new_size > holdings["available_shares"] + own_remaining:
            raise ValueError("Replacement exceeds owned shares; the original order was left intact")
    await cancel_pending_order(client, session, order)
    if order.status == "FILLED":
        raise ValueError("The original order filled during cancellation; no replacement was submitted")
    if size is None:
        new_size = max(0, order.size - (order.filled_size or 0))
    if order.side == "sell":
        from app.services.order_submission import sell_holdings

        holdings = await sell_holdings(client, order.token_id)
        if new_size > holdings["available_shares"]:
            raise ValueError("Replacement exceeds the shares now available; no replacement was submitted")

    response = await client.place_limit_order(
        order.token_id,
        order.side,
        new_price,
        new_size,
        order_type=new_duration,
        condition_id=order.condition_id,
        **({"expiration": new_expiration} if new_expiration is not None else {}),
    )
    clob_order_id = str(response.get("clob_order_id"))
    replacement = PendingOrder(
        clob_order_id=clob_order_id,
        token_id=order.token_id,
        condition_id=order.condition_id,
        side=order.side,
        price=new_price,
        size=new_size,
        purpose=order.purpose,
        question=order.question,
        outcome=order.outcome,
        position_id=order.position_id,
        stop_loss_enabled=order.stop_loss_enabled if stop_loss_enabled is None else stop_loss_enabled,
        take_profit_enabled=order.take_profit_enabled if take_profit_enabled is None else take_profit_enabled,
        stop_loss=new_stop_loss,
        take_profit=new_take_profit,
        trailing_stop=trailing_stop if update_trailing else order.trailing_stop,
        time_in_force=new_duration,
        expiration=new_expiration,
        strategy=order.strategy,
    )
    session.add(replacement)
    session.add(
        RunLog(
            strategy_key=order.strategy,
            action="edit_pending_order",
            payload_json={
                "replaced_order_id": order.id,
                "replaced_clob_order_id": order.clob_order_id,
                "price": new_price,
                "size": new_size,
            },
            result_json=response if isinstance(response, dict) else {"raw": str(response)},
            live=True,
        )
    )
    await session.commit()
    return replacement


def _order_fill_status(response: Any, requested_size: float) -> tuple[bool, bool, float]:
    """Returns (is_filled, is_cancelled, matched_size) from a ``get_order()``
    response, tolerating several plausible field-name variants — see the
    module docstring.

    Confirmed live: a resting order reports ``status: "LIVE"`` with
    ``size_matched``/``original_size`` as numeric strings. Also confirmed
    live (unexpectedly): the endpoint can return a bare ``null`` body with
    HTTP 200 for an order that's still genuinely open on the book — not
    documented, cause unconfirmed. Treat any non-dict response as "unknown,
    leave it pending" rather than crashing — never assume it means filled or
    cancelled.
    """
    if not isinstance(response, dict):
        return False, False, 0.0
    status = str(response.get("status") or response.get("order_status") or "").upper()
    matched = market_parsing.number(
        response, "size_matched", "matched_size", "filled_size", "matchedAmount", default=0.0
    )
    cancelled = status in {"CANCELED", "CANCELLED", "EXPIRED"} or bool(response.get("canceled"))
    filled = status in {"FILLED", "MATCHED", "COMPLETE", "COMPLETED"} or matched >= requested_size - 1e-6
    return filled, cancelled, matched


async def _market_has_closed(client: TradingDeskClient, condition_id: str) -> bool:
    if not condition_id:
        return False
    try:
        detail = await client.market_detail(condition_id)
    except TradingDeskError:
        return False
    return bool(detail.get("closed"))


@serialized_order_update
async def check_pending_orders(client: TradingDeskClient, session: AsyncSession) -> None:
    pending = (await session.scalars(select(PendingOrder).where(PendingOrder.status == "OPEN"))).all()
    for order in pending:
        try:
            try:
                response = await client.get_order(order.clob_order_id)
            except TradingDeskError:
                continue

            filled, cancelled, matched = _order_fill_status(response, order.size)
            if not filled and not cancelled and matched <= (order.filled_size or 0):
                # A resting order on a market that has since closed/resolved
                # can't fill any more — Polymarket purges it, which is why
                # ``get_order`` returns that ambiguous ``null`` rather than a
                # normal LIVE/CANCELLED status (see ``_order_fill_status``'s
                # docstring). Without this check the order sits marked OPEN
                # forever since nothing else ever revisits it.
                if await _market_has_closed(client, order.condition_id or ""):
                    order.status = "CANCELLED"
                    session.add(
                        RunLog(
                            strategy_key=order.strategy,
                            action="pending_order_market_closed",
                            payload_json={"clob_order_id": order.clob_order_id, "condition_id": order.condition_id},
                            result_json={},
                            live=True,
                        )
                    )
                    await session.commit()
                continue

        except Exception:
            # One order's unexpected response shape must never abort the
            # whole cycle (and with it, the WebSocket broadcast) — skip it
            # this cycle and retry next time.
            continue

        await apply_order_fill(session, order, filled, cancelled, matched)


async def apply_order_fill(session, order, filled, cancelled, matched):
    cumulative_size = matched if matched > 0 else (order.size if filled else order.filled_size)
    matched_size = max(0, cumulative_size - (order.filled_size or 0))
    order.filled_size = max(order.filled_size or 0, cumulative_size)
    if filled:
        order.status = "FILLED"
        order.filled_at = datetime.now(UTC)
    elif cancelled:
        order.status = "CANCELLED"
    if matched_size <= 0:
        await session.commit()
        return

    if order.purpose == "unmanaged":
        # Visibility does not authorize stop-loss/take-profit management.
        await session.commit()
        return

    if order.purpose == "open":
        existing = await session.scalar(select(PositionRow).where(PositionRow.token_id == order.token_id))
        if existing is None:
            session.add(
                PositionRow(
                    token_id=order.token_id,
                    condition_id=order.condition_id,
                    strategy=order.strategy,
                    team=f"{order.question} [{order.outcome}]",
                    question=order.question,
                    stop_loss_enabled=order.stop_loss_enabled,
                    take_profit_enabled=order.take_profit_enabled,
                    trailing_stop=order.trailing_stop,
                    trailing_high_water=None,
                    entry_price=order.price,
                    shares=matched_size,
                    status="OPEN",
                    stop_loss=order.stop_loss if order.stop_loss is not None else 0.20,
                    take_profit=order.take_profit if order.take_profit is not None else 0.50,
                )
            )
        elif existing.status == "OPEN":
            # Topping up an already-open position (a second limit buy on
            # the same token while the first is still held) — average the
            # fill into it rather than dropping it; the fill is real money
            # spent either way.
            total_shares = existing.shares + matched_size
            if total_shares > 0:
                existing.entry_price = (
                    existing.entry_price * existing.shares + order.price * matched_size
                ) / total_shares
            existing.shares = total_shares
            if order.trailing_stop is not None:
                existing.trailing_stop = order.trailing_stop
            existing.entry_price_source = "estimate"
            existing.entry_fee_basis = None
        else:
            # ``Position.token_id`` is unique, so re-entering a token we
            # previously closed a position in can't insert a second row —
            # without this branch the fill silently vanished from
            # tracking (still a real, filled order on the exchange, just
            # invisible here: no Open Positions row, no stop-loss/
            # take-profit monitoring). Revive this row as the new open
            # position instead of dropping the fill.
            existing.condition_id = order.condition_id
            existing.strategy = order.strategy
            existing.team = f"{order.question} [{order.outcome}]"
            existing.question = order.question
            existing.entry_price = order.price
            existing.entry_price_source = "estimate"
            existing.entry_fee_basis = None
            existing.exit_price_source = None
            existing.shares = matched_size
            existing.status = "OPEN"
            existing.stop_loss_enabled = order.stop_loss_enabled
            existing.take_profit_enabled = order.take_profit_enabled
            existing.trailing_stop = order.trailing_stop
            existing.trailing_high_water = None
            existing.stop_loss = order.stop_loss if order.stop_loss is not None else 0.20
            existing.take_profit = order.take_profit if order.take_profit is not None else 0.50
            existing.opened_at = datetime.now(UTC)
            existing.exit_request_id = None
            existing.closed_at = None
            existing.closed_reason = None
            existing.exit_price = None
    else:
        position = await session.get(PositionRow, order.position_id) if order.position_id else None
        if position is not None and position.status == "OPEN":
            previous_shares = position.shares
            position.shares = max(0, position.shares - matched_size)
            if position.entry_fee_basis is not None and previous_shares > 0:
                position.entry_fee_basis *= position.shares / previous_shares
            if position.shares <= 0.0000005:
                position.status = "CLOSED_LIMIT"
                position.closed_at = datetime.now(UTC)
                position.closed_reason = "Limit exit filled"
                position.exit_price = order.price
                position.exit_price_source = "estimate"

    session.add(
        RunLog(
            strategy_key=order.strategy,
            action="limit_order_filled" if filled else "limit_order_partial_fill",
            payload_json={"clob_order_id": order.clob_order_id, "purpose": order.purpose},
            result_json={"matched_size": matched_size, "price": order.price},
            live=True,
        )
    )
    await session.commit()
