from __future__ import annotations

from fastapi import Request

from app.clients.trading_desk_client import TradingDeskClient
from app.db.base import get_session
from app.monitor.manager import MonitorManager

get_db_session = get_session


async def get_trading_desk_client(request: Request) -> TradingDeskClient:
    return request.app.state.trading_desk_client


async def get_monitor_manager(request: Request) -> MonitorManager:
    return request.app.state.monitor_manager
