"""Repositório para Appointment."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, select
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


appointment_repo = AppointmentRepository()
