"""Unified order history, reconstructed primarily from the Trading Desk API's
own trade history (see ``closed_trade_rows`` docstring) so it survives even
if our local DB's position records are ever lost.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import PendingOrder
from app.db.models import Position as PositionRow
from app.db.models import RunLog
from app.deps import get_db_session, get_trading_desk_client
from app.safety import assert_live_confirmed
from app.schemas.orders import KillSwitchRequest
from app.services.managed_positions import closed_trade_rows, manual_exit

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("")
async def list_orders(
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    rows = await closed_trade_rows(client, session)
    rows.sort(key=lambda row: row["closed_at"] or "", reverse=True)
    return rows


@router.post("/kill-switch")
async def kill_switch(
    body: KillSwitchRequest,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    """Cancel every open order across every market (the exchange's own
    kill-switch, ``POST /v1/orders/cancel-all``), then reconcile our local
    ``PendingOrder`` rows to match. With ``close_positions=true`` also market-
    sells every open ``Position`` — a full flatten, not just cancelling
    resting orders.
    """
    assert_live_confirmed(body.confirm)
    try:
        cancel_result = await client.cancel_all()
    except TradingDeskError as error:
        raise HTTPException(status_code=502, detail=f"cancel-all failed: {error.body}") from error

    open_orders = (
        await session.scalars(select(PendingOrder).where(PendingOrder.status == "OPEN"))
    ).all()
    for order in open_orders:
        order.status = "CANCELLED"

    closed_positions: list[dict] = []
    if body.close_positions:
        open_positions = (
            await session.scalars(select(PositionRow).where(PositionRow.status == "OPEN"))
        ).all()
        for row in open_positions:
            try:
                await manual_exit(client, session, row)
            except TradingDeskError:
                continue
            closed_positions.append({"position_id": row.id, "token_id": row.token_id})

    session.add(
        RunLog(
            strategy_key="kill_switch",
            action="kill_switch",
            payload_json={"close_positions": body.close_positions},
            result_json={
                "cancel_all": cancel_result,
                "orders_cancelled": len(open_orders),
                "positions_closed": closed_positions,
            },
            live=True,
        )
    )
    await session.commit()
    return {
        "cancel_all": cancel_result,
        "orders_cancelled": len(open_orders),
        "positions_closed": closed_positions,
    }
