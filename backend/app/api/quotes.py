from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.deps import get_trading_desk_client
from app.services.order_rules import get_order_rules
from app.services.order_submission import sell_holdings
from app.services.quotes import get_market_prices, get_quote

router = APIRouter(prefix="/api/markets", tags=["quotes"])


@router.get("/{token_id}/quote")
async def quote_endpoint(
    token_id: str,
    side: str = Query(pattern="^(buy|sell)$"),
    amount: float = Query(gt=0),
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    return await get_quote(client, token_id, side, amount)


@router.get("/{token_id}/rules")
async def order_rules_endpoint(
    token_id: str,
    condition_id: str | None = None,
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    try:
        return await get_order_rules(client, token_id, condition_id)
    except TradingDeskError as error:
        raise HTTPException(502, "Unable to fetch exchange trading rules") from error


@router.get("/{token_id}/holdings")
async def holdings_endpoint(
    token_id: str,
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    try:
        return await sell_holdings(client, token_id)
    except (TradingDeskError, ValueError) as error:
        raise HTTPException(502, "Unable to verify available shares") from error


@router.get("/{token_id}/prices")
async def market_prices_endpoint(
    token_id: str,
    client: TradingDeskClient = Depends(get_trading_desk_client),
) -> dict:
    try:
        return await get_market_prices(client, token_id)
    except TradingDeskError as error:
        raise HTTPException(502, "Live market prices are unavailable") from error
