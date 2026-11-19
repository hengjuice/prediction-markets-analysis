"""Upstream availability, independent from the dashboard WebSocket."""

import asyncio
import time
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.deps import get_trading_desk_client

router = APIRouter(prefix="/api/trading-desk", tags=["connection"])


@router.get("/status")
async def trading_desk_status(client: TradingDeskClient = Depends(get_trading_desk_client)) -> dict:
    started = time.perf_counter()
    status = "online"
    try:
        response = await asyncio.wait_for(client.health(), timeout=5)
        if not isinstance(response, dict):
            status = "degraded"
        elif str(response.get("status", "")).lower() in {"error", "down", "unhealthy", "degraded", "failed"}:
            status = "degraded"
    except (TradingDeskError, httpx.HTTPError, TimeoutError):
        status = "offline"
    return {
        "status": status,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "checked_at": datetime.now(UTC).isoformat(),
    }
