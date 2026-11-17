"""Repositório para User."""

from uuid import UUID

from sqlalchemy import func, or_, select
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

    async def list_for_clinic(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        q: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[User], int]:
        stmt = select(User).where(User.clinic_id == clinic_id)
        if q:
            stmt = stmt.where(
                or_(User.name.ilike(f"%{q}%"), User.email.ilike(f"%{q}%"))
            )
        if role is not None:
            stmt = stmt.where(User.role == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
        count_q = select(func.count()).select_from(stmt.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        stmt = stmt.order_by(User.name).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows), total


user_repo = UserRepository()
