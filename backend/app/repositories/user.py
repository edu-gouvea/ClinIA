"""Repositório para User."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, session: AsyncSession, email: str) -> User | None:
        result = await session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def get_for_clinic(
        self, session: AsyncSession, id: UUID, clinic_id: UUID
    ) -> User | None:
        result = await session.execute(
            select(User).where(User.id == id, User.clinic_id == clinic_id)
        )
        return result.scalar_one_or_none()


user_repo = UserRepository()
