"""Serviço mínimo de handoff para atendente humano."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import DomainEvent, get_event_bus
from app.models.conversation import Conversation, ConversationStatus, HumanHandoff


async def request_handoff(
    session: AsyncSession,
    *,
    clinic_id: UUID,
    conversation_id: UUID,
    reason: str | None = None,
    requested_by: str = "agent",
) -> HumanHandoff:
    """Muda conversa para waiting_human, cria HumanHandoff e publica evento."""
    conv = await session.get(Conversation, conversation_id)
    if conv is None:
        raise ValueError("Conversa não encontrada.")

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

    await get_event_bus().publish(
        DomainEvent(
            name="handoff.requested",
            payload={
                "handoff_id": str(handoff.id),
                "conversation_id": str(conversation_id),
                "clinic_id": str(clinic_id),
                "reason": reason,
            },
        )
    )
    return handoff
