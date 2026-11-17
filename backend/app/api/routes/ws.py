"""WebSocket routes para tempo real."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.config import get_settings
from app.core.security import decode_token

router = APIRouter(tags=["websocket"])


async def _authenticate_ws(websocket: WebSocket, token: str) -> dict | None:
    """Valida JWT e retorna payload. Fecha com 4401 se inválido."""
    settings = get_settings()
    try:
        payload = decode_token(token, settings)
        if payload.get("type") != "access":
            raise ValueError("Token inválido.")
        return payload
    except Exception:
        await websocket.close(code=4401)
        return None


@router.websocket("/ws/events")
async def ws_crm_events(
    websocket: WebSocket,
    token: str = Query(...),
) -> None:
    """WebSocket para o CRM — recebe eventos da clínica em tempo real."""
    from app.models.user import UserRole

    payload = await _authenticate_ws(websocket, token)
    if payload is None:
        return

    role = payload.get("role")
    if role not in (UserRole.ADMIN, UserRole.ATTENDANT):
        await websocket.close(code=4403)
        return

    clinic_id = payload.get("clinic_id")
    if not clinic_id:
        await websocket.close(code=4401)
        return

    await websocket.accept()

    hub = websocket.app.state.hub
    topic = f"clinic:{clinic_id}"
    hub.subscribe(topic, websocket)

    try:
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=25.0)
            except TimeoutError:
                try:
                    await websocket.send_json({"type": "ping"})
                except Exception:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(topic, websocket)


@router.websocket("/ws/simulator/{clinic_slug}")
async def ws_simulator(
    websocket: WebSocket,
    clinic_slug: str,
    token: str = Query(...),
    phone: str = Query(...),
) -> None:
    """WebSocket para o simulador — recebe respostas do agente em tempo real."""
    payload = await _authenticate_ws(websocket, token)
    if payload is None:
        return

    settings = get_settings()
    if not settings.simulator_enabled:
        await websocket.close(code=4403)
        return

    from app.core.database import get_session_factory
    from app.repositories.clinic import clinic_repo

    factory = get_session_factory()
    async with factory() as session:
        clinic = await clinic_repo.get_by_slug(session, clinic_slug)
    if clinic is None:
        await websocket.close(code=4404)
        return

    await websocket.accept()

    hub = websocket.app.state.hub
    topic = f"simulator:{clinic.id}:{phone}"
    hub.subscribe(topic, websocket)

    try:
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=25.0)
            except TimeoutError:
                try:
                    await websocket.send_json({"type": "ping"})
                except Exception:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(topic, websocket)
