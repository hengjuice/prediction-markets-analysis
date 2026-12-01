from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.trading_desk_client import TradingDeskClient
from app.db.models import ExecutionFill
from app.deps import get_db_session, get_trading_desk_client
from app.services.execution_accounting import execution_report
from app.services.fill_ledger import account_key, utc

router = APIRouter(prefix="/api/executions", tags=["executions"])


@router.get("")
async def executions(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    return await execution_report(client, session, limit, offset)


@router.post("/sync")
async def request_sync(request: Request) -> dict:
    request.app.state.fill_sync_manager.request_sync()
    return {"status": "requested", "message": "Read-only fill synchronization requested; no order will be placed"}


@router.get("/{order_id}/fills")
async def order_fills(
    order_id: str,
    session: AsyncSession = Depends(get_db_session),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    rows = (
        await session.scalars(
            select(ExecutionFill)
            .where(ExecutionFill.account_key == account_key(client), ExecutionFill.order_id == order_id)
            .order_by(ExecutionFill.matched_at, ExecutionFill.fill_key)
        )
    ).all()
    return [
        dict(
            fill_key=row.fill_key,
            trade_id=row.trade_id,
            side=row.side.lower(),
            shares=float(row.size),
            price=float(row.price),
            fee=float(row.fee) if row.fee is not None else None,
            fee_source=row.fee_source,
            role=row.role,
            matched_at=utc(row.matched_at).isoformat(),
        )
        for row in rows
    ]
