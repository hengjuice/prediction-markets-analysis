from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.api import (
    balance,
    connection,
    discovery,
    executions,
    markets,
    orders,
    pending_orders,
    portfolio,
    positions,
    quotes,
    resolved,
    runs,
    strategies,
    submissions,
    trading_tools,
    ws,
)
from app.api.strategies import DEFAULT_CONFIGS, TRADING_DEFAULTS_KEY
from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.config import get_settings
from app.db.base import ensure_schema_ready, session_factory
from app.db.models import StrategyConfig
from app.monitor.fill_sync import FillSyncManager
from app.monitor.manager import MonitorManager
from app.monitor.position_prices import PositionPrices
from app.monitor.resolution_sync import ResolutionSync
from app.monitor.watch_worker import WatchWorker
from app.services.market_stream import AccountStream
from app.services.polymarket_discovery import PolymarketDiscovery


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await ensure_schema_ready()
    client = TradingDeskClient(settings.base_url, email=settings.user_email, password=settings.user_password)
    await client.login()
    app.state.trading_desk_client = client
    app.state.polymarket_discovery = PolymarketDiscovery()

    poll_seconds = DEFAULT_CONFIGS[TRADING_DEFAULTS_KEY]["poll_seconds"]
    async with session_factory() as session:
        row = await session.scalar(select(StrategyConfig).where(StrategyConfig.strategy_key == TRADING_DEFAULTS_KEY))
        if row is not None and "poll_seconds" in row.config_json:
            poll_seconds = row.config_json["poll_seconds"]

    monitor_manager = MonitorManager(client, session_factory, poll_seconds=poll_seconds)
    app.state.monitor_manager = monitor_manager
    fill_sync_manager = FillSyncManager(client, session_factory)
    app.state.fill_sync_manager = fill_sync_manager
    await fill_sync_manager.start()

    def on_account_event():
        fill_sync_manager.request_sync()
        monitor_manager.poll_interval.wake.set()

    account_stream = AccountStream(on_account_event)
    app.state.account_stream = account_stream
    watch_worker = WatchWorker(client, session_factory)
    await account_stream.start()
    await watch_worker.start()

    try:
        await monitor_manager.start()
        resolution_sync = ResolutionSync(
            client, session_factory, monitor_manager.broadcaster, monitor_manager.poll_interval.wake
        )
        app.state.resolution_sync = resolution_sync
        await resolution_sync.start()
        app.state.position_prices = PositionPrices(session_factory, monitor_manager.broadcaster)
        await app.state.position_prices.start()
        yield
    finally:
        if hasattr(app.state, "position_prices"):
            await app.state.position_prices.stop()
        if hasattr(app.state, "resolution_sync"):
            await app.state.resolution_sync.stop()
        await account_stream.stop()
        await watch_worker.stop()
        await monitor_manager.stop()
        await fill_sync_manager.stop()
        try:
            await client.logout()
        except TradingDeskError:
            pass
        await app.state.polymarket_discovery.close()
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
app.include_router(connection.router)
app.include_router(submissions.router)
app.include_router(executions.router)
app.include_router(trading_tools.router)
app.include_router(discovery.router)


@app.get("/api/health")
async def health(request: Request) -> dict:
    manager: MonitorManager = request.app.state.monitor_manager
    return {"status": "ok", "monitor_running": manager.is_running}


@app.get("/api/config/live-status")
async def live_status() -> dict:
    return {"live_trading": str(get_settings().live_trading) == "1"}
