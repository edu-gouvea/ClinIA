"""Repositório para Conversation."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, ConversationStatus
from app.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    model = Conversation

    async def get_open_by_phone(
        self,
        session: AsyncSession,
        phone: str,
        channel: str,
        clinic_id: UUID,
    ) -> Conversation | None:
        result = await session.execute(
            select(Conversation).where(
                Conversation.contact_phone == phone,
                Conversation.channel == channel,
                Conversation.clinic_id == clinic_id,
                Conversation.status != ConversationStatus.CLOSED,
            )
        )
        return result.scalar_one_or_none()


conversation_repo = ConversationRepository()
