"""WebSocket de tempo real: avisa o CRM que dados da clínica mudaram."""

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.errors import UnauthorizedError
from app.core.security import decode_token

router = APIRouter()

AUTH_TIMEOUT = 10
PING_INTERVAL = 25


@router.websocket("/ws/events")
async def events(websocket: WebSocket) -> None:
    """A primeira mensagem do cliente deve ser ``{"type": "auth", "token": "<access token>"}``.

    O token não vai na URL para não aparecer em logs de acesso.
    """
    await websocket.accept()
    try:
        hello = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT)
        claims = decode_token(websocket.app.state.settings, str(hello.get("token", "")), "access")
    except (UnauthorizedError, TimeoutError, ValueError, AttributeError):
        await websocket.close(code=4401)
        return
    except WebSocketDisconnect:
        return

    hub = websocket.app.state.realtime
    queue = hub.subscribe(claims.clinic_id)
    await websocket.send_json({"type": "ready"})

    async def forward() -> None:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), PING_INTERVAL)
            except TimeoutError:
                event = {"type": "ping"}
            await websocket.send_json(event)

    sender = asyncio.create_task(forward())
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sender
        hub.unsubscribe(claims.clinic_id, queue)
