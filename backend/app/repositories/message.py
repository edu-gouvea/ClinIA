"""Repositório para Message."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Message
from app.repositories.base import BaseRepository


class MessageRepository(BaseRepository[Message]):
    model = Message

    async def list_for_conversation(
        self,
        session: AsyncSession,
        conversation_id: UUID,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Message], int]:
        return await self.list(
            session,
            clinic_id,
            page=page,
            page_size=page_size,
            conversation_id=conversation_id,
        )


message_repo = MessageRepository()
