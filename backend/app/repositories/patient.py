"""Repositório para Patient."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.repositories.base import BaseRepository


class PatientRepository(BaseRepository[Patient]):
    model = Patient

    async def get_by_phone(
        self,
        session: AsyncSession,
        phone: str,
        clinic_id: UUID,
    ) -> Patient | None:
        result = await session.execute(
            select(Patient).where(
                Patient.phone == phone,
                Patient.clinic_id == clinic_id,
            )
        )
        return result.scalar_one_or_none()

    async def search(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        q: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Patient], int]:
        stmt = select(Patient).where(Patient.clinic_id == clinic_id)
        if q:
            stmt = stmt.where(
                or_(
                    Patient.name.ilike(f"%{q}%"),
                    Patient.phone.ilike(f"%{q}%"),
                )
            )
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total: int = (await session.execute(count_stmt)).scalar_one()
        stmt = stmt.order_by(Patient.name).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows), total


patient_repo = PatientRepository()
