"""Repositório para Patient."""

from uuid import UUID

from sqlalchemy import select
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


patient_repo = PatientRepository()
