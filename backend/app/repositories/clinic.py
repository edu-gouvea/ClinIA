"""Repositório para Clinic (sem filtro de clinic_id — Clinic é o tenant raiz)."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.clinic import Clinic
from app.repositories.base import BaseRepository


class ClinicRepository(BaseRepository[Clinic]):
    model = Clinic

    async def get(self, session: AsyncSession, id: UUID, clinic_id: UUID | None = None) -> Clinic | None:  # noqa: E501
        result = await session.execute(select(Clinic).where(Clinic.id == id))
        return result.scalar_one_or_none()

    async def list_all(
        self,
        session: AsyncSession,
        page: int = 1,
        page_size: int = 20,
        include_inactive: bool = False,
    ) -> tuple[list[Clinic], int]:
        q = select(Clinic)
        if not include_inactive:
            q = q.where(Clinic.is_active.is_(True))
        count_q = select(func.count()).select_from(q.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        q = q.order_by(Clinic.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(q)).scalars().all()
        return list(rows), total

    async def get_by_slug(self, session: AsyncSession, slug: str) -> Clinic | None:
        result = await session.execute(select(Clinic).where(Clinic.slug == slug))
        return result.scalar_one_or_none()


clinic_repo = ClinicRepository()
