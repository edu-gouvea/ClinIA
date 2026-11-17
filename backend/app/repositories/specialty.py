"""Repositório para Specialty."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.specialty import Specialty
from app.repositories.base import BaseRepository


class SpecialtyRepository(BaseRepository[Specialty]):
    model = Specialty

    async def get_by_name(
        self, session: AsyncSession, clinic_id: UUID, name: str
    ) -> Specialty | None:
        result = await session.execute(
            select(Specialty).where(
                Specialty.clinic_id == clinic_id,
                Specialty.name == name,
            )
        )
        return result.scalar_one_or_none()

    async def list_by_name(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        include_inactive: bool = False,
    ) -> tuple[list[Specialty], int]:
        q = select(Specialty).where(Specialty.clinic_id == clinic_id)
        if not include_inactive:
            q = q.where(Specialty.is_active.is_(True))
        count_q = select(func.count()).select_from(q.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        q = q.order_by(Specialty.name).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(q)).scalars().all()
        return list(rows), total


specialty_repo = SpecialtyRepository()
