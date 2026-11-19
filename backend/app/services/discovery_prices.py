"""Public CLOB browse marks; no credentials or order submission methods."""

import asyncio
import json
import math
import re

from websockets.asyncio.client import connect

from app.services.market_stream import MARKET_URL, heartbeat, price, update_prices


def tokens_from(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 200:
        raise ValueError("Choose between 1 and 200 outcome tokens")
    if any(not isinstance(token, str) or not re.fullmatch(r"[0-9]{1,100}", token) for token in values):
        raise ValueError("Invalid outcome token")
    return sorted(set(values))


def browse_quote(state):
    bid, ask, last = (price(state.get(key)) for key in ("best_bid", "best_ask", "last_price"))
    value, basis = None, "unavailable"
    if bid is not None and ask is not None and bid > ask:
        pass  # A crossed quote is not a usable market mark.
    elif bid is not None and ask is not None and ask - bid <= 0.1000000001:
        value, basis = (bid + ask) / 2, "midpoint"
    elif last is not None:
        value, basis = last, "last_trade"
    elif bid is not None or ask is not None:
        basis = "awaiting_last_trade"
    return {**{k: v for k, v in state.items() if not k.startswith("_")}, "price": value, "price_basis": basis}


def book_quote(book, fetched_at):
    def levels(side):
        result = []
        for row in book.get(side, []):
            if not isinstance(row, dict):
                continue
            value = price(row.get("price"))
            try:
                size = float(row.get("size", 0))
            except (TypeError, ValueError):
                continue
            if value is not None and math.isfinite(size) and size > 0:
                result.append(value)
        return result

    bids, asks = levels("bids"), levels("asks")
    return browse_quote(
        dict(
            token_id=str(book.get("asset_id") or ""),
            best_bid=max(bids, default=None),
            best_ask=min(asks, default=None),
            last_price=price(book.get("last_trade_price")),
            source="rest",
            fetched_at=fetched_at,
        )
    )


async def public_quotes(tokens):
    """One upstream subscription for a displayed group, coalesced at 200 ms."""
    tokens = set(tokens_from(tokens))
    async with connect(MARKET_URL, open_timeout=8, close_timeout=2, max_queue=128) as ws:
        await ws.send(json.dumps({"type": "market", "assets_ids": sorted(tokens), "custom_feature_enabled": True}))
        states, dirty = {}, set()

        async def receive():
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=25)
                if raw == "PONG":
                    continue
                events = json.loads(raw)
                for event in events if isinstance(events, list) else [events]:
                    if not isinstance(event, dict):
                        continue
                    affected = {str(event.get("asset_id") or "")}
                    if event.get("event_type") == "price_change":
                        affected = {
                            str(row.get("asset_id") or "")
                            for row in event.get("price_changes", [])
                            if isinstance(row, dict)
                        }
                    for token in affected & tokens:
                        previous = states.get(
                            token,
                            dict(token_id=token, best_bid=None, best_ask=None, last_price=None, source="websocket"),
                        )
                        try:
                            current = update_prices(previous, event, token)
                        except (TypeError, ValueError, KeyError, OverflowError):
                            continue
                        if current != previous:
                            if event.get("event_type") == "book" and event.get("last_trade_price") is not None:
                                current["last_price"] = price(event["last_trade_price"])
                            states[token] = current
                            dirty.add(token)

        tasks = [asyncio.create_task(heartbeat(ws)), asyncio.create_task(receive())]
        try:
            while True:
                await asyncio.sleep(0.2)
                for task in tasks:
                    if task.done():
                        task.result()
                        raise RuntimeError("Market stream stopped")
                changed = list(dirty)
                dirty.clear()
                if changed:
                    yield [browse_quote(states[token]) for token in changed]
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
