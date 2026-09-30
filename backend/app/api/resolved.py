from __future__ import annotations

from fastapi import APIRouter, Depends

from app.clients.trading_desk_client import TradingDeskClient
from app.deps import get_trading_desk_client
from app.services.managed_positions import resolved_market_rows

router = APIRouter(prefix="/api/resolved-markets", tags=["resolved-markets"])


@router.get("")
async def list_resolved_markets(
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    return await resolved_market_rows(client)
