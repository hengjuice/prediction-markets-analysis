from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.api import (
    balance,
    markets,
    orders,
    pending_orders,
    portfolio,
    positions,
    quotes,
    resolved,
    runs,
    strategies,
    ws,
)
from app.api.strategies import DEFAULT_CONFIGS
from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.config import get_settings
from app.db.base import ensure_schema_ready, session_factory
from app.db.models import StrategyConfig
from app.monitor.manager import MonitorManager


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await ensure_schema_ready()
    client = TradingDeskClient(
        settings.base_url, email=settings.user_email, password=settings.user_password
    )
    await client.login()
    app.state.trading_desk_client = client

    poll_seconds = DEFAULT_CONFIGS["managed_team_bets"]["poll_seconds"]
    async with session_factory() as session:
        row = await session.scalar(
            select(StrategyConfig).where(StrategyConfig.strategy_key == "managed_team_bets")
        )
        if row is not None and "poll_seconds" in row.config_json:
            poll_seconds = row.config_json["poll_seconds"]

    monitor_manager = MonitorManager(client, session_factory, poll_seconds=poll_seconds)
    await monitor_manager.start()
    app.state.monitor_manager = monitor_manager

    try:
        yield
    finally:
        await monitor_manager.stop()
        try:
            await client.logout()
        except TradingDeskError:
            pass
        await client.aclose()


app = FastAPI(title="Trading Console API", lifespan=lifespan)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(positions.router)
app.include_router(resolved.router)
app.include_router(balance.router)
app.include_router(strategies.router)
app.include_router(runs.router)
app.include_router(markets.router)
app.include_router(orders.router)
app.include_router(portfolio.router)
app.include_router(quotes.router)
app.include_router(pending_orders.router)
app.include_router(ws.router)


@app.get("/api/health")
async def health(request: Request) -> dict:
    manager: MonitorManager = request.app.state.monitor_manager
    return {"status": "ok", "monitor_running": manager.is_running}


@app.get("/api/config/live-status")
async def live_status() -> dict:
    return {"live_trading": str(get_settings().live_trading) == "1"}
