"""Serviço de transferência para atendimento humano."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.core.events import DomainEvent, get_event_bus
from app.models.conversation import ConversationStatus, HumanHandoff

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


async def request_handoff(
    session: AsyncSession,
    *,
    clinic_id: UUID,
    conversation_id: UUID,
    reason: str | None = None,
    requested_by: str = "agent",
) -> HumanHandoff:
    """Muda conversa para WAITING_HUMAN e cria registro de handoff."""
    from app.repositories.conversation import conversation_repo

    conv = await conversation_repo.get(session, conversation_id, clinic_id)
    if conv is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("Conversa não encontrada.")

    conv.status = ConversationStatus.WAITING_HUMAN
    await session.flush()

    handoff = HumanHandoff(
        clinic_id=clinic_id,
        conversation_id=conversation_id,
        reason=reason,
        requested_by=requested_by,
        requested_at=datetime.now(UTC),
    )
    session.add(handoff)
    await session.flush()

    await get_event_bus().publish(DomainEvent(
        name="handoff.requested",
        payload={
            "id": str(handoff.id),
            "clinic_id": str(clinic_id),
            "conversation_id": str(conversation_id),
            "reason": reason,
            "requested_by": requested_by,
        },
    ))
    return handoff
