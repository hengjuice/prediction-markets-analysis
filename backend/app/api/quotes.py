from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.clients.trading_desk_client import TradingDeskClient
from app.deps import get_trading_desk_client
from app.services.quotes import get_quote

router = APIRouter(prefix="/api/markets", tags=["quotes"])


@router.get("/{token_id}/quote")
async def quote_endpoint(
    token_id: str,
    side: str = Query(pattern="^(buy|sell)$"),
    amount: float = Query(gt=0),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    return await get_quote(client, token_id, side, amount)
