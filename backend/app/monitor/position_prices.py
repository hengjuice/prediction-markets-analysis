"""Multiplexed public market ticks for open positions, independent of account polling."""

import asyncio
import json
import logging
import random
import time

from sqlalchemy import select
from websockets.asyncio.client import connect

from app.db.models import Position
from app.services.market_stream import MARKET_URL, heartbeat, update_prices


class PositionPrices:
    def __init__(self, factory, broadcaster):
        self.factory, self.broadcaster = factory, broadcaster
        self.task = None
        self.status = "starting"
        self.states = {}

    async def tokens(self):
        async with self.factory() as session:
            return set(await session.scalars(select(Position.token_id).where(Position.status == "OPEN")))

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def subscriptions(self, ws, tokens):
        while True:
            await asyncio.sleep(2)
            latest = await self.tokens()
            add, remove = latest - tokens, tokens - latest
            if add:
                await ws.send(
                    json.dumps({"assets_ids": sorted(add), "operation": "subscribe", "custom_feature_enabled": True})
                )
            if remove:
                await ws.send(json.dumps({"assets_ids": sorted(remove), "operation": "unsubscribe"}))
            for token in remove:
                self.states.pop(token, None)
            tokens.clear()
            tokens.update(latest)

    async def flush(self, dirty):
        while True:
            await asyncio.sleep(0.2)
            tokens = list(dirty)
            dirty.clear()
            ticks = []
            for token in tokens:
                state = self.states.get(token, {})
                if state.get("best_bid") is None:
                    continue
                if state.get("best_ask") is not None and state["best_bid"] > state["best_ask"]:
                    continue
                if abs(time.time() - state.get("_timestamp", 0)) > 15:
                    continue
                ticks.append({k: v for k, v in state.items() if not k.startswith("_")})
            if ticks:
                await self.broadcaster.broadcast({"type": "position_prices", "prices": ticks})

    async def run(self):
        delay = 1
        while True:
            tasks = []
            try:
                tokens = await self.tokens()
                if not tokens:
                    self.status = "idle"
                    await asyncio.sleep(2)
                    continue
                self.status = "connecting"
                self.states = {}
                async with connect(MARKET_URL, open_timeout=8, close_timeout=2, max_queue=128) as ws:
                    await ws.send(
                        json.dumps({"type": "market", "assets_ids": sorted(tokens), "custom_feature_enabled": True})
                    )
                    self.status = "connected"
                    delay = 1
                    dirty = set()
                    tasks = [
                        asyncio.create_task(heartbeat(ws)),
                        asyncio.create_task(self.subscriptions(ws, tokens)),
                        asyncio.create_task(self.flush(dirty)),
                    ]
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=25)
                        for task in tasks:
                            if task.done():
                                task.result()
                                raise RuntimeError("Position price worker stopped")
                        if raw == "PONG":
                            continue
                        events = json.loads(raw)
                        for event in events if isinstance(events, list) else [events]:
                            if not isinstance(event, dict):
                                continue
                            affected = {str(event.get("asset_id") or "")}
                            if event.get("event_type") == "price_change":
                                affected = {
                                    str(r.get("asset_id") or "")
                                    for r in event.get("price_changes", [])
                                    if isinstance(r, dict)
                                }
                            for token in affected & tokens:
                                previous = self.states.get(
                                    token,
                                    {
                                        "token_id": token,
                                        "best_bid": None,
                                        "best_ask": None,
                                        "last_price": None,
                                        "source": "websocket",
                                    },
                                )
                                try:
                                    current = update_prices(previous, event, token)
                                except (ValueError, TypeError, KeyError):
                                    continue
                                if current != previous:
                                    self.states[token] = current
                                    dirty.add(token)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.status = "reconnecting"
                logging.getLogger(__name__).warning("Position market stream disconnected; REST monitoring continues")
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(delay + random.random())
            delay = min(30, delay * 2)
