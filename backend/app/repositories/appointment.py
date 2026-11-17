"""Repositório para Appointment."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment, AppointmentStatus
from app.repositories.base import BaseRepository


class AppointmentRepository(BaseRepository[Appointment]):
    model = Appointment

    async def get_pending_reschedule(
        self,
        session: AsyncSession,
        original_id: UUID,
        clinic_id: UUID,
    ) -> Appointment | None:
        """Retorna o agendamento de remarcação pendente para o original."""
        result = await session.execute(
            select(Appointment).where(
                and_(
                    Appointment.rescheduled_from_id == original_id,
                    Appointment.clinic_id == clinic_id,
                    Appointment.status == AppointmentStatus.PENDING,
                )
            )
        )
        return result.scalar_one_or_none()

    async def list_for_professional(
        self,
        session: AsyncSession,
        professional_id: UUID,
        clinic_id: UUID,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[Appointment]:
        q = select(Appointment).where(
            Appointment.professional_id == professional_id,
            Appointment.clinic_id == clinic_id,
        )
        if date_from:
            q = q.where(Appointment.starts_at >= date_from)
        if date_to:
            q = q.where(Appointment.starts_at <= date_to)
        q = q.order_by(Appointment.starts_at)
        result = await session.execute(q)
        return list(result.scalars().all())


    async def list_with_filters(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        professional_id: UUID | None = None,
        specialty_id: UUID | None = None,
        patient_id: UUID | None = None,
        status: str | None = None,
    ) -> tuple[list[Appointment], int]:
        stmt = select(Appointment).where(Appointment.clinic_id == clinic_id)
        if date_from:
            stmt = stmt.where(Appointment.starts_at >= date_from)
        if date_to:
            stmt = stmt.where(Appointment.starts_at <= date_to)
        if professional_id:
            stmt = stmt.where(Appointment.professional_id == professional_id)
        if specialty_id:
            stmt = stmt.where(Appointment.specialty_id == specialty_id)
        if patient_id:
            stmt = stmt.where(Appointment.patient_id == patient_id)
        if status:
            stmt = stmt.where(Appointment.status == status)
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total: int = (await session.execute(count_stmt)).scalar_one()
        stmt = stmt.order_by(Appointment.starts_at).offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows), total


appointment_repo = AppointmentRepository()
