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
