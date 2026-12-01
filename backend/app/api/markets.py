from __future__ import annotations

from fastapi import APIRouter, Depends

from app.clients.trading_desk_client import TradingDeskClient
from app.deps import get_trading_desk_client
from app.services.market_browser import browse_markets
from app.services.market_categories import CATEGORIES

router = APIRouter(prefix="/api/markets", tags=["markets"])


@router.get("")
async def list_browsable_markets(
    keyword: str = "",
    limit: int = 60,
    category: str | None = None,
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> list[dict]:
    return await browse_markets(client, keyword, limit, category)


@router.get("/categories")
async def list_categories() -> list[str]:
    return CATEGORIES
