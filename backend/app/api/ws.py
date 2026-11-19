from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.monitor.manager import MonitorManager

router = APIRouter()


@router.websocket("/ws/positions")
async def positions_ws(websocket: WebSocket) -> None:
    manager: MonitorManager = websocket.app.state.monitor_manager
    await manager.broadcaster.connect(websocket)
    try:
        while True:
            # Clients don't send anything meaningful; just keep the socket
            # open and detect disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await manager.broadcaster.disconnect(websocket)


@router.websocket("/ws/market/{token_id}")
async def market_ws(websocket: WebSocket, token_id: str):
    import asyncio
    import re

    from app.services.market_stream import public_prices

    if not re.fullmatch(r"[0-9]{1,100}", token_id):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    async def send():
        try:
            async for prices in public_prices(token_id):
                await websocket.send_json(prices)
        except asyncio.CancelledError:
            raise
        except Exception:
            await websocket.close(code=1013)

    async def receive():
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@router.websocket("/ws/discovery")
async def discovery_ws(websocket: WebSocket):
    import asyncio

    from app.services.discovery_prices import public_quotes, tokens_from

    await websocket.accept()
    try:
        body = await asyncio.wait_for(websocket.receive_json(), timeout=5)
        tokens = tokens_from(body.get("token_ids") if isinstance(body, dict) else None)
    except WebSocketDisconnect:
        return
    except (ValueError, TypeError, TimeoutError):
        await websocket.close(code=1008)
        return

    async def send():
        try:
            async for quotes in public_quotes(tokens):
                await websocket.send_json({"type": "discovery_prices", "prices": quotes})
        except asyncio.CancelledError:
            raise
        except Exception:
            try:
                await websocket.close(code=1013)
            except RuntimeError:
                pass

    async def receive():
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        pass
    finally:
        for task in tasks:
            task.cancel()
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            pass
