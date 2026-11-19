from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import PendingOrder
from app.deps import get_db_session, get_trading_desk_client
from app.safety import assert_live_confirmed
from app.schemas.pending_order import (
    CancelMarketRequest,
    CancelSelectedRequest,
    EditPendingOrderRequest,
    TrackPendingOrderRequest,
)
from app.services.bulk_cancellation import cancel_market_orders, cancel_selected_orders
from app.services.market_metadata import fetch_price_and_metadata
from app.services.order_lock import order_state_lock
from app.services.order_reconciliation import track_order
from app.services.pending_orders import cancel_pending_order, edit_pending_order
from app.services.submission_intents import execute_submission

router = APIRouter(prefix="/api/pending-orders", tags=["pending-orders"])


def _serialize(order: PendingOrder, current_price: float | None = None, metadata: dict | None = None) -> dict:
    row = {
        "id": order.id,
        "clob_order_id": order.clob_order_id,
        "token_id": order.token_id,
        "condition_id": order.condition_id,
        "side": order.side,
        "price": order.price,
        "size": order.size,
        "filled_size": order.filled_size,
        "confirmed_size": order.confirmed_size,
        "average_fill_price": order.average_fill_price,
        "confirmed_fees": order.confirmed_fees,
        "status": order.status,
        "purpose": order.purpose,
        "question": order.question,
        "outcome": order.outcome,
        "position_id": order.position_id,
        "trailing_stop": order.trailing_stop,
        "time_in_force": order.time_in_force,
        "expiration": order.expiration,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
        "stop_loss_enabled": order.stop_loss_enabled,
        "take_profit_enabled": order.take_profit_enabled,
        "stop_loss": order.stop_loss,
        "take_profit": order.take_profit,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "current_price": current_price,
    }
    row.update(metadata or {})
    return row


@router.get("")
async def list_pending_orders(
    status: str = "open",
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    query = select(PendingOrder)
    if status == "open":
        query = query.where(PendingOrder.status == "OPEN")
    elif status != "all":
        raise HTTPException(status_code=400, detail="status must be one of: open, all")
    rows = (await session.scalars(query.order_by(PendingOrder.created_at.desc()))).all()

    results: list[dict] = []
    for row in rows:
        try:
            current_price, metadata = await fetch_price_and_metadata(
                client, row.question, row.token_id, row.condition_id or ""
            )
        except (TradingDeskError, ValueError):
            current_price, metadata = None, {}
        results.append(_serialize(row, current_price, metadata))
    return results


@router.post("/cancel-selected")
async def cancel_selected_endpoint(
    body: CancelSelectedRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    return await cancel_selected_orders(client, session, body.order_ids, body.confirm)


@router.post("/cancel-market")
async def cancel_market_endpoint(
    body: CancelMarketRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    try:
        return await cancel_market_orders(client, session, body.market, body.asset_id, body.confirm)
    except (TradingDeskError, ValueError, httpx.HTTPError, TimeoutError) as error:
        raise HTTPException(
            502, "Unable to verify exchange orders in the requested market; no bulk cancellation was submitted"
        ) from error


@router.post("/{order_id}/cancel")
async def cancel_order_endpoint(
    order_id: int,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    order = await session.get(PendingOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="pending order not found")
    if order.status != "OPEN":
        raise HTTPException(status_code=409, detail=f"order is not open (status={order.status})")
    async with order_state_lock:
        await session.refresh(order)
        if order.status != "OPEN":
            raise HTTPException(409, "order is no longer open")
        try:
            await cancel_pending_order(client, session, order)
        except TradingDeskError as error:
            raise HTTPException(502, detail=str(error.body)) from error
    return _serialize(order)


@router.post("/{order_id}/track")
async def track_order_endpoint(
    order_id: int,
    body: TrackPendingOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    if not body.confirm:
        raise HTTPException(400, "Confirm automatic position management with confirm=true")
    order = await session.get(PendingOrder, order_id)
    if order is None:
        raise HTTPException(404, "pending order not found")
    try:
        order = await track_order(client, session, order, body.stop_loss, body.take_profit)
    except TradingDeskError as error:
        raise HTTPException(502, "Unable to verify exchange order") from error
    return _serialize(order)


async def _edit_order_endpoint(
    order_id: int,
    body: EditPendingOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    """Change a resting order's price, size, and/or stop-loss/take-profit.

    Price/size changes place a real replacement order (cancel-then-replace —
    see ``edit_pending_order``'s docstring) and require the same live-trading
    confirmation as any other order-placing action. A stop-loss/take-profit-
    only edit is a local metadata update with no exchange call, so it's
    exempt — same precedent as ``PATCH /api/positions/{id}/risk``.
    """
    if body.price is not None or body.size is not None or body.time_in_force is not None or body.expiration is not None:
        assert_live_confirmed(body.confirm)
    order = await session.get(PendingOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="pending order not found")
    try:
        replacement = await edit_pending_order(
            client,
            session,
            order,
            price=body.price,
            size=body.size,
            stop_loss=body.stop_loss,
            take_profit=body.take_profit,
            stop_loss_enabled=body.stop_loss_enabled,
            take_profit_enabled=body.take_profit_enabled,
            trailing_stop=body.trailing_stop,
            update_trailing="trailing_stop" in body.model_fields_set,
            time_in_force=body.time_in_force,
            expiration=body.expiration,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"edit order failed: {error.body}") from error
    return _serialize(replacement)


@router.patch("/{order_id}")
async def edit_order_endpoint(
    order_id: int,
    body: EditPendingOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    if body.price is None and body.size is None and body.time_in_force is None and body.expiration is None:
        return await _edit_order_endpoint(order_id, body, session, client)
    assert_live_confirmed(body.confirm)
    return await execute_submission(
        session,
        client,
        body.request_id,
        f"edit:{order_id}",
        body.model_dump(mode="json", exclude={"request_id", "confirm"}),
        lambda guarded: _edit_order_endpoint(order_id, body, session, guarded),
    )
