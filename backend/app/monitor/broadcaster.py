"""WebSocket connection registry and fan-out for live position updates."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from fastapi import WebSocket


class Broadcaster:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._snapshot = None
        self._prices = {}
        self._resolved = {}

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            if self._snapshot is not None:
                await websocket.send_json(self._snapshot)
            fresh = [
                row
                for row in self._prices.values()
                if time.time() - datetime.fromisoformat(row["fetched_at"]).timestamp() < 15
            ]
            if fresh:
                await websocket.send_json({"type": "position_prices", "prices": fresh})
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def broadcast(self, message: dict) -> None:
        async with self._lock:
            kind = message.get("type")
            if kind == "positions_resolved":
                for position_id in message["position_ids"]:
                    self._resolved[position_id] = (
                        datetime.fromisoformat(message["closed_at"]).replace(tzinfo=UTC).timestamp()
                    )
                if self._snapshot is not None:
                    self._snapshot = {
                        **self._snapshot,
                        "positions": [p for p in self._snapshot["positions"] if p["id"] not in self._resolved],
                    }
            elif kind == "snapshot":
                positions = []
                for row in message["positions"]:
                    closed_at = self._resolved.get(row["id"])
                    opened_at = (
                        datetime.fromisoformat(row["opened_at"]).replace(tzinfo=UTC).timestamp()
                        if row.get("opened_at")
                        else 0
                    )
                    if closed_at is not None and opened_at <= closed_at:
                        continue
                    self._resolved.pop(row["id"], None)
                    positions.append(row)
                message = {**message, "positions": positions}
                self._snapshot = message
            elif kind == "position_prices":
                for row in message["prices"]:
                    self._prices[row["token_id"]] = row
                self._prices = {
                    token: row
                    for token, row in self._prices.items()
                    if time.time() - datetime.fromisoformat(row["fetched_at"]).timestamp() < 15
                }
            connections = list(self._connections)
        stale: list[WebSocket] = []
        for connection in connections:
            try:
                await connection.send_json(message)
            except Exception:
                stale.append(connection)
        if stale:
            async with self._lock:
                for connection in stale:
                    self._connections.discard(connection)
