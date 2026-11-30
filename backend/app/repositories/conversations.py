"""Conversas, sessões, mensagens, encaminhamentos e auditoria. Tudo filtrado por clínica."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.models import AiRun, AuditEvent, Conversation, ConversationSession, HumanHandoff, Message

if TYPE_CHECKING:
    import uuid


async def get_conversation(
    session: AsyncSession, clinic_id: uuid.UUID, conversation_id: uuid.UUID, *, lock: bool = False
) -> Conversation | None:
    query = select(Conversation).where(Conversation.clinic_id == clinic_id, Conversation.id == conversation_id)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def conversation_for_patient(
    session: AsyncSession, clinic_id: uuid.UUID, patient_id: uuid.UUID, *, lock: bool = False
) -> Conversation | None:
    query = select(Conversation).where(Conversation.clinic_id == clinic_id, Conversation.patient_id == patient_id)
    query = query.order_by(Conversation.created_at.desc()).limit(1)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def list_conversations(session: AsyncSession, clinic_id: uuid.UUID) -> list[Conversation]:
    query = select(Conversation).where(Conversation.clinic_id == clinic_id)
    return list(await session.scalars(query.order_by(Conversation.created_at, Conversation.id)))


async def list_sessions(
    session: AsyncSession, clinic_id: uuid.UUID, conversation_id: uuid.UUID | None = None
) -> list[ConversationSession]:
    query = select(ConversationSession).where(ConversationSession.clinic_id == clinic_id)
    if conversation_id:
        query = query.where(ConversationSession.conversation_id == conversation_id)
    return list(await session.scalars(query.order_by(ConversationSession.opened_at, ConversationSession.id)))


async def current_session(
    session: AsyncSession, clinic_id: uuid.UUID, conversation_id: uuid.UUID
) -> ConversationSession | None:
    """A sessão aberta ou, se a conversa está encerrada, a mais recente."""
    rows = await list_sessions(session, clinic_id, conversation_id)
    return next((row for row in rows if row.closed_at is None), rows[-1] if rows else None)


async def list_messages(
    session: AsyncSession, clinic_id: uuid.UUID, session_id: uuid.UUID | None = None
) -> list[Message]:
    query = select(Message).where(Message.clinic_id == clinic_id)
    if session_id:
        query = query.where(Message.session_id == session_id)
    return list(await session.scalars(query.order_by(Message.created_at, Message.id)))


async def message_by_key(session: AsyncSession, clinic_id: uuid.UUID, key: str, *, lock: bool = False):
    query = select(Message).where(Message.clinic_id == clinic_id, Message.idempotency_key == key)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def message_by_external_id(session: AsyncSession, clinic_id: uuid.UUID, external_id: str) -> Message | None:
    query = select(Message).where(Message.clinic_id == clinic_id, Message.external_id == external_id)
    return await session.scalar(query.with_for_update())


async def list_handoffs(
    session: AsyncSession, clinic_id: uuid.UUID, session_id: uuid.UUID | None = None
) -> list[HumanHandoff]:
    query = select(HumanHandoff).where(HumanHandoff.clinic_id == clinic_id)
    if session_id:
        query = query.where(HumanHandoff.session_id == session_id)
    return list(await session.scalars(query.order_by(HumanHandoff.requested_at, HumanHandoff.id)))


async def audit_events(session: AsyncSession, clinic_id: uuid.UUID, entity_types: tuple[str, ...]):
    query = select(AuditEvent).where(AuditEvent.clinic_id == clinic_id, AuditEvent.entity_type.in_(entity_types))
    return list(await session.scalars(query.order_by(AuditEvent.created_at, AuditEvent.id)))


async def ai_runs(session: AsyncSession, clinic_id: uuid.UUID, session_id: uuid.UUID) -> list[AiRun]:
    query = select(AiRun).where(AiRun.clinic_id == clinic_id, AiRun.session_id == session_id)
    return list(await session.scalars(query.order_by(AiRun.created_at, AiRun.id)))


async def session_conversation(
    session: AsyncSession, clinic_id: uuid.UUID, session_id: uuid.UUID
) -> Conversation | None:
    query = (
        select(Conversation)
        .join(
            ConversationSession,
            (ConversationSession.clinic_id == Conversation.clinic_id)
            & (ConversationSession.conversation_id == Conversation.id),
        )
        .where(Conversation.clinic_id == clinic_id, ConversationSession.id == session_id)
    )
    return await session.scalar(query)
