from __future__ import annotations

from fastapi import APIRouter, Depends

from app.clients.trading_desk_client import TradingDeskClient
from app.deps import get_trading_desk_client
from app.services.account import account_summary

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/balance")
async def get_balance(client: TradingDeskClient = Depends(get_trading_desk_client)) -> dict:
    return await account_summary(client)
