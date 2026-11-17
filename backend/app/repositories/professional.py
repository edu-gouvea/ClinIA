"""Repositório para Professional."""

from uuid import UUID

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.professional import Professional, professional_specialties
from app.repositories.base import BaseRepository


class ProfessionalRepository(BaseRepository[Professional]):
    model = Professional

    async def set_specialties(
        self,
        session: AsyncSession,
        professional_id: UUID,
        specialty_ids: list[UUID],
    ) -> None:
        await session.execute(
            delete(professional_specialties).where(
                professional_specialties.c.professional_id == professional_id
            )
        )
        if specialty_ids:
            await session.execute(
                insert(professional_specialties),
                [
                    {"professional_id": professional_id, "specialty_id": sid}
                    for sid in specialty_ids
                ],
            )
        await session.flush()

    async def list_with_filters(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        q: str | None = None,
        specialty_id: UUID | None = None,
        include_inactive: bool = False,
    ) -> tuple[list[Professional], int]:
        stmt = select(Professional).where(Professional.clinic_id == clinic_id)
        if not include_inactive:
            stmt = stmt.where(Professional.is_active.is_(True))
        if q:
            stmt = stmt.where(Professional.name.ilike(f"%{q}%"))
        if specialty_id:
            subq = select(professional_specialties.c.professional_id).where(
                professional_specialties.c.specialty_id == specialty_id
            )
            stmt = stmt.where(Professional.id.in_(subq))
        count_q = select(func.count()).select_from(stmt.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        stmt = stmt.order_by(Professional.name).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows), total

    async def get_future_active_appointments(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        professional_id: UUID,
    ) -> list:
        from datetime import UTC, datetime

        from app.models.appointment import Appointment, AppointmentStatus

        now = datetime.now(UTC)
        result = await session.execute(
            select(Appointment).where(
                Appointment.clinic_id == clinic_id,
                Appointment.professional_id == professional_id,
                Appointment.status.in_(
                    [AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED]
                ),
                Appointment.starts_at > now,
            )
        )
        return list(result.scalars().all())


professional_repo = ProfessionalRepository()
