"""Polymarket public prices and optional private events; REST remains authoritative."""

import asyncio
import json
import logging
import random
import time
from datetime import UTC, datetime

from websockets.asyncio.client import connect

from app.config import get_settings

MARKET_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
USER_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/user"


def price(value):
    try:
        value = float(value)
        return value if 0 <= value <= 1 else None
    except (TypeError, ValueError):
        return None


def update_prices(state, event, token):
    """Only matching, ordered price events can refresh the displayed quote."""
    kind = event.get("event_type")
    if kind == "price_change":
        changes = [r for r in event.get("price_changes", []) if r.get("asset_id") == token]
        for row in changes:
            state = update_prices(
                state, {**row, "event_type": "best_bid_ask", "timestamp": event.get("timestamp")}, token
            )
        return state
    if event.get("asset_id") != token or kind not in {"book", "best_bid_ask", "last_trade_price"}:
        return state
    try:
        stamp = float(event["timestamp"]) / 1000
        if stamp < state.get("_timestamp", 0) or abs(time.time() - stamp) > 30:
            return state
    except (KeyError, ValueError, TypeError):
        return state
    state = {**state, "_timestamp": stamp}
    if kind in {"book", "best_bid_ask"}:
        state["_book_at"] = stamp
    if kind == "book":
        state["best_bid"] = max(
            (
                p
                for r in event.get("bids", [])
                if (p := price(r.get("price"))) is not None and float(r.get("size", 0)) > 0
            ),
            default=None,
        )
        state["best_ask"] = min(
            (
                p
                for r in event.get("asks", [])
                if (p := price(r.get("price"))) is not None and float(r.get("size", 0)) > 0
            ),
            default=None,
        )
    elif kind == "best_bid_ask":
        state["best_bid"], state["best_ask"] = price(event.get("best_bid")), price(event.get("best_ask"))
    else:
        state["last_price"] = price(event.get("price"))
    if stamp - state.get("_book_at", 0) > 15:
        state["best_bid"] = state["best_ask"] = None
    state["spread"] = (
        state["best_ask"] - state["best_bid"]
        if state.get("best_ask") is not None and state.get("best_bid") is not None
        else None
    )
    state["fetched_at"] = datetime.fromtimestamp(stamp, UTC).isoformat()
    return state


async def heartbeat(ws):
    while True:
        await asyncio.sleep(10)
        await ws.send("PING")


async def public_prices(token):
    async with connect(MARKET_URL, open_timeout=8, close_timeout=2, max_queue=32) as ws:
        await ws.send(json.dumps({"type": "market", "assets_ids": [token], "custom_feature_enabled": True}))
        task = asyncio.create_task(heartbeat(ws))
        state = dict(
            token_id=token, best_bid=None, best_ask=None, last_price=None, spread=None, warnings=[], source="websocket"
        )
        try:
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=25)
                if raw == "PONG":
                    continue
                events = json.loads(raw)
                for event in events if isinstance(events, list) else [events]:
                    if not isinstance(event, dict):
                        continue
                    new = update_prices(state, event, token)
                    if new != state:
                        state = new
                        yield {k: v for k, v in state.items() if not k.startswith("_")}
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class AccountStream:
    def __init__(self, on_event):
        self.on_event = on_event
        self.task = None
        self.status = "not_configured"
        self.last_event_at = None

    async def start(self):
        settings = get_settings()
        if settings.polymarket_user_stream_enabled and all(
            [settings.polymarket_api_key, settings.polymarket_api_secret, settings.polymarket_api_passphrase]
        ):
            self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self):
        settings = get_settings()
        delay = 1
        while True:
            task = None
            try:
                self.status = "connecting"
                async with connect(USER_URL, open_timeout=8, close_timeout=2) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "type": "user",
                                "auth": {
                                    "apiKey": settings.polymarket_api_key,
                                    "secret": settings.polymarket_api_secret,
                                    "passphrase": settings.polymarket_api_passphrase,
                                },
                            }
                        )
                    )
                    self.status = "connected_unverified"
                    self.on_event()  # Always reconcile after reconnect, including missed events.
                    task = asyncio.create_task(heartbeat(ws))
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=25)
                        if raw == "PONG":
                            continue
                        events = json.loads(raw)
                        for event in events if isinstance(events, list) else [events]:
                            if isinstance(event, dict) and event.get("event_type") in {"order", "trade"}:
                                self.status = "receiving"
                                delay = 1
                                self.last_event_at = datetime.now(UTC).isoformat()
                                self.on_event()  # Never apply balances/fills from an unaudited stream event.
            except asyncio.CancelledError:
                raise
            except Exception:
                self.status = "reconnecting"
                logging.getLogger(__name__).warning("Account stream disconnected; REST reconciliation remains active")
            finally:
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(delay + random.random())
            delay = min(60, delay * 2)
