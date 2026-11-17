"""Repositório para Insurance."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.insurance import Insurance
from app.repositories.base import BaseRepository


class InsuranceRepository(BaseRepository[Insurance]):
    model = Insurance

    async def get_by_name(
        self, session: AsyncSession, clinic_id: UUID, name: str
    ) -> Insurance | None:
        result = await session.execute(
            select(Insurance).where(
                Insurance.clinic_id == clinic_id,
                Insurance.name == name,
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
    ) -> tuple[list[Insurance], int]:
        q = select(Insurance).where(Insurance.clinic_id == clinic_id)
        if not include_inactive:
            q = q.where(Insurance.is_active.is_(True))
        count_q = select(func.count()).select_from(q.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        q = q.order_by(Insurance.name).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(q)).scalars().all()
        return list(rows), total


insurance_repo = InsuranceRepository()
