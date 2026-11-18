"""Serviço de ações do atendente sobre conversas."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models.conversation import (
    Conversation,
    ConversationStatus,
    DeliveryStatus,
    Message,
    MessageDirection,
    MessageSenderType,
)
from app.models.user import UserRole
from app.repositories.conversation import conversation_repo

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.realtime.hub import RealtimeHub

logger = logging.getLogger(__name__)


async def assign_conversation(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    clinic_id: UUID,
    assign_to_user_id: UUID,
    actor_user_id: UUID,
    actor_role: str,
    hub: RealtimeHub,
) -> None:
    """Assume a conversa para um atendente. waiting_human/human → human."""
    from sqlalchemy import select

    from app.core.events import DomainEvent, get_event_bus
    from app.models.conversation import HumanHandoff
    from app.services.audit import record as audit_record

    if actor_role == UserRole.ATTENDANT and assign_to_user_id != actor_user_id:
        raise ForbiddenError("Atendente só pode assumir para si mesmo.")

    conv = await conversation_repo.get(session, conversation_id, clinic_id)
    if conv is None:
        raise NotFoundError("Conversa não encontrada.")

    if conv.status not in (ConversationStatus.WAITING_HUMAN, ConversationStatus.HUMAN):
        raise ConflictError(f"Conversa em status '{conv.status}' não pode ser assumida.")

    if (
        conv.assigned_user_id is not None
        and conv.assigned_user_id != assign_to_user_id
        and actor_role != UserRole.ADMIN
    ):
        raise ConflictError("Conversa já assumida por outro atendente.")

    result = await session.execute(
        select(HumanHandoff)
        .where(
            HumanHandoff.conversation_id == conversation_id,
            HumanHandoff.accepted_at.is_(None),
        )
        .order_by(HumanHandoff.requested_at.desc())
        .limit(1)
    )
    handoff = result.scalar_one_or_none()
    if handoff:
        handoff.accepted_by_user_id = assign_to_user_id
        handoff.accepted_at = datetime.now(UTC)

    conv.status = ConversationStatus.HUMAN
    conv.assigned_user_id = assign_to_user_id
    await session.flush()

    await get_event_bus().publish(DomainEvent(
        name="conversation.updated",
        payload={
            "id": str(conversation_id),
            "clinic_id": str(clinic_id),
            "status": ConversationStatus.HUMAN,
            "assigned_user_id": str(assign_to_user_id),
        },
    ))
    await hub.publish(f"clinic:{clinic_id}", {
        "type": "conversation.updated",
        "data": {
            "id": str(conversation_id),
            "status": ConversationStatus.HUMAN,
            "assignedUserId": str(assign_to_user_id),
        },
    })

    await audit_record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="assign_conversation",
        entity_type="conversation",
        entity_id=conversation_id,
        data={"assign_to_user_id": str(assign_to_user_id)},
    )


async def send_attendant_message(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    clinic_id: UUID,
    actor_user_id: UUID,
    actor_role: str,
    text: str,
    hub: RealtimeHub,
    channel_adapter: object,
) -> Message:
    """Envia mensagem de atendente. Só assignee ou admin pode enviar."""
    from app.services.audit import record as audit_record

    conv = await conversation_repo.get(session, conversation_id, clinic_id)
    if conv is None:
        raise NotFoundError("Conversa não encontrada.")

    if conv.status != ConversationStatus.HUMAN:
        raise ConflictError("Conversa não está em atendimento humano.")

    if actor_role == UserRole.ATTENDANT and conv.assigned_user_id != actor_user_id:
        raise ForbiddenError("Apenas o atendente responsável pode enviar mensagens.")

    external_id, delivery_status = await channel_adapter.send(conv, text)  # type: ignore[union-attr]

    msg = Message(
        clinic_id=clinic_id,
        conversation_id=conversation_id,
        direction=MessageDirection.OUTBOUND,
        sender_type=MessageSenderType.ATTENDANT,
        sender_user_id=actor_user_id,
        content=text,
        external_id=external_id,
        delivery_status=delivery_status or DeliveryStatus.SENT,
        metadata_={},
    )
    session.add(msg)
    conv.last_message_at = datetime.now(UTC)
    await session.flush()

    await hub.publish(f"clinic:{clinic_id}", {
        "type": "message.created",
        "data": {
            "id": str(msg.id),
            "conversation_id": str(conversation_id),
            "direction": "outbound",
            "sender_type": "attendant",
            "sender_user_id": str(actor_user_id),
            "content": text,
        },
    })

    await audit_record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="send_message",
        entity_type="conversation",
        entity_id=conversation_id,
        data={"content_length": len(text)},
    )

    return msg


async def release_conversation(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    clinic_id: UUID,
    actor_user_id: UUID,
    hub: RealtimeHub,
    channel_adapter: object,
) -> None:
    """Devolve conversa ao bot (human → bot). Envia aviso ao paciente."""
    from sqlalchemy import select

    from app.core.events import DomainEvent, get_event_bus
    from app.models.conversation import HumanHandoff
    from app.services.audit import record as audit_record
    from app.services.conversations.templates import release_to_bot

    conv = await conversation_repo.get(session, conversation_id, clinic_id)
    if conv is None:
        raise NotFoundError("Conversa não encontrada.")

    if conv.status != ConversationStatus.HUMAN:
        raise ConflictError(f"Conversa em status '{conv.status}' não pode ser devolvida ao bot.")

    result = await session.execute(
        select(HumanHandoff)
        .where(
            HumanHandoff.conversation_id == conversation_id,
            HumanHandoff.returned_to_bot_at.is_(None),
        )
        .order_by(HumanHandoff.requested_at.desc())
        .limit(1)
    )
    handoff = result.scalar_one_or_none()
    if handoff:
        handoff.returned_to_bot_at = datetime.now(UTC)

    conv.status = ConversationStatus.BOT
    conv.assigned_user_id = None
    await session.flush()

    try:
        await _send_system_message(session, hub, channel_adapter, conv, release_to_bot())
    except Exception as exc:
        logger.error("release_notification_failed", exc_info=exc)

    await get_event_bus().publish(DomainEvent(
        name="conversation.updated",
        payload={
            "id": str(conversation_id),
            "clinic_id": str(clinic_id),
            "status": ConversationStatus.BOT,
        },
    ))
    await hub.publish(f"clinic:{clinic_id}", {
        "type": "conversation.updated",
        "data": {"id": str(conversation_id), "status": ConversationStatus.BOT},
    })

    await audit_record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="release_conversation",
        entity_type="conversation",
        entity_id=conversation_id,
    )


async def close_conversation(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    clinic_id: UUID,
    actor_user_id: UUID,
    hub: RealtimeHub,
) -> None:
    """Encerra conversa (qualquer status → closed)."""
    from sqlalchemy import select

    from app.core.events import DomainEvent, get_event_bus
    from app.models.conversation import HumanHandoff
    from app.services.audit import record as audit_record

    conv = await conversation_repo.get(session, conversation_id, clinic_id)
    if conv is None:
        raise NotFoundError("Conversa não encontrada.")

    if conv.status == ConversationStatus.CLOSED:
        raise ConflictError("Conversa já encerrada.")

    result = await session.execute(
        select(HumanHandoff).where(
            HumanHandoff.conversation_id == conversation_id,
            HumanHandoff.resolved_at.is_(None),
        )
    )
    for h in result.scalars().all():
        h.resolved_at = datetime.now(UTC)

    conv.status = ConversationStatus.CLOSED
    conv.closed_at = datetime.now(UTC)
    await session.flush()

    await get_event_bus().publish(DomainEvent(
        name="conversation.updated",
        payload={
            "id": str(conversation_id),
            "clinic_id": str(clinic_id),
            "status": ConversationStatus.CLOSED,
        },
    ))
    await hub.publish(f"clinic:{clinic_id}", {
        "type": "conversation.updated",
        "data": {"id": str(conversation_id), "status": ConversationStatus.CLOSED},
    })

    await audit_record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="close_conversation",
        entity_type="conversation",
        entity_id=conversation_id,
    )


async def _send_system_message(
    session: AsyncSession,
    hub: RealtimeHub,
    channel_adapter: object,
    conv: Conversation,
    text: str,
) -> Message:
    """Persiste mensagem de sistema e publica no hub."""
    external_id, delivery_status = await channel_adapter.send(conv, text)  # type: ignore[union-attr]

    msg = Message(
        clinic_id=conv.clinic_id,
        conversation_id=conv.id,
        direction=MessageDirection.OUTBOUND,
        sender_type=MessageSenderType.SYSTEM,
        content=text,
        external_id=external_id,
        delivery_status=delivery_status or DeliveryStatus.SENT,
        metadata_={"system": True},
    )
    session.add(msg)
    conv.last_message_at = datetime.now(UTC)
    await session.flush()

    await hub.publish(f"clinic:{conv.clinic_id}", {
        "type": "message.created",
        "data": {
            "id": str(msg.id),
            "conversation_id": str(conv.id),
            "direction": "outbound",
            "sender_type": "system",
            "content": text,
        },
    })
    return msg
