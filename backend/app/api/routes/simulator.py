"""Rotas do simulador de conversa."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.config import get_settings
from app.core.errors import ForbiddenError, NotFoundError
from app.models.user import User, UserRole
from app.repositories.clinic import clinic_repo
from app.repositories.conversation import conversation_repo
from app.schemas.base import APISchema
from app.services.channels.base import InboundMessage

router = APIRouter(tags=["simulator"])

_ALL_ROLES = (UserRole.ADMIN, UserRole.ATTENDANT)
_logger = logging.getLogger(__name__)


def _check_enabled() -> None:
    if not get_settings().simulator_enabled:
        raise ForbiddenError("Simulador não está habilitado.")


class SimulatorMessageIn(APISchema):
    phone: str
    name: str | None = None
    text: str


class SimulatorMessageOut(APISchema):
    message_id: uuid.UUID


@router.post(
    "/simulator/{clinic_slug}/messages",
    response_model=SimulatorMessageOut,
    status_code=202,
)
async def simulator_send(
    clinic_slug: str,
    body: SimulatorMessageIn,
    request: Request,
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> SimulatorMessageOut:
    """Envia uma mensagem simulada ao agente."""
    _check_enabled()

    clinic = await clinic_repo.get_by_slug(session, clinic_slug)
    if clinic is None or clinic.id != user.clinic_id:
        raise NotFoundError("Clínica não encontrada.")

    msg = InboundMessage(
        channel="simulator",
        channel_account_id=clinic_slug,
        external_id=None,
        from_phone=body.phone,
        from_name=body.name,
        text=body.text,
        received_at=datetime.now(UTC),
    )

    app_state = request.app.state
    task = asyncio.create_task(_run_pipeline(msg, app_state))
    app_state.background_tasks.add(task)
    task.add_done_callback(app_state.background_tasks.discard)

    return SimulatorMessageOut(message_id=uuid.uuid4())


async def _run_pipeline(msg: InboundMessage, app_state: object) -> None:
    from app.core.database import get_session_factory
    from app.services.conversations.pipeline import handle_inbound

    factory = get_session_factory()
    try:
        async with factory() as session:
            await handle_inbound(
                msg=msg,
                session=session,
                hub=app_state.hub,  # type: ignore[attr-defined]
                agent=app_state.agent,  # type: ignore[attr-defined]
                settings=app_state.settings,  # type: ignore[attr-defined]
                channel_adapter=app_state.simulator_channel,  # type: ignore[attr-defined]
            )
    except Exception:
        _logger.error("pipeline_error", exc_info=True)


@router.get("/simulator/{clinic_slug}/history")
async def simulator_history(
    clinic_slug: str,
    phone: str = Query(...),
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> dict:
    """Retorna histórico de mensagens do simulador para um telefone."""
    _check_enabled()
    clinic = await clinic_repo.get_by_slug(session, clinic_slug)
    if clinic is None or clinic.id != user.clinic_id:
        raise NotFoundError("Clínica não encontrada.")

    from sqlalchemy import select

    from app.models.conversation import Message

    conv = await conversation_repo.get_open_by_phone(session, phone, "simulator", clinic.id)
    if conv is None:
        return {"messages": []}

    result = await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )
    msgs = result.scalars().all()
    return {
        "messages": [
            {
                "id": str(m.id),
                "direction": m.direction,
                "sender_type": m.sender_type,
                "content": m.content,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ]
    }


@router.post("/simulator/{clinic_slug}/reset", status_code=204)
async def simulator_reset(
    clinic_slug: str,
    phone: str = Query(...),
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> None:
    """Fecha a conversa simulada para um telefone."""
    _check_enabled()
    clinic = await clinic_repo.get_by_slug(session, clinic_slug)
    if clinic is None or clinic.id != user.clinic_id:
        raise NotFoundError("Clínica não encontrada.")

    conv = await conversation_repo.get_open_by_phone(session, phone, "simulator", clinic.id)
    if conv:
        from app.models.conversation import ConversationStatus
        conv.status = ConversationStatus.CLOSED
        conv.closed_at = datetime.now(UTC)
        await session.flush()
