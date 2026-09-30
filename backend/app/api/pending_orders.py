from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import PendingOrder
from app.deps import get_db_session, get_trading_desk_client
from app.safety import assert_live_confirmed
from app.schemas.pending_order import EditPendingOrderRequest
from app.services.market_metadata import fetch_price_and_metadata
from app.services.pending_orders import cancel_pending_order, edit_pending_order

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
        "status": order.status,
        "purpose": order.purpose,
        "question": order.question,
        "outcome": order.outcome,
        "position_id": order.position_id,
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
    await cancel_pending_order(client, session, order)
    return _serialize(order)


@router.patch("/{order_id}")
async def edit_order_endpoint(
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
    if body.price is not None or body.size is not None:
        assert_live_confirmed(body.confirm)
    order = await session.get(PendingOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="pending order not found")
    try:
        replacement = await edit_pending_order(
            client, session, order,
            price=body.price, size=body.size,
            stop_loss=body.stop_loss, take_profit=body.take_profit,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"edit order failed: {error.body}") from error
    return _serialize(replacement)
