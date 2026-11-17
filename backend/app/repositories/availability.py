"""Repositórios para AvailabilityRule e AvailabilityBlock."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.availability import AvailabilityBlock, AvailabilityRule
from app.repositories.base import BaseRepository


class AvailabilityRuleRepository(BaseRepository[AvailabilityRule]):
    model = AvailabilityRule

    async def list_for_professional(
        self,
        session: AsyncSession,
        professional_id: UUID,
        clinic_id: UUID,
    ) -> list[AvailabilityRule]:
        result = await session.execute(
            select(AvailabilityRule)
            .where(
                AvailabilityRule.professional_id == professional_id,
                AvailabilityRule.clinic_id == clinic_id,
            )
            .order_by(AvailabilityRule.weekday, AvailabilityRule.start_time)
        )
        return list(result.scalars().all())

    async def replace_for_professional(
        self,
        session: AsyncSession,
        professional_id: UUID,
        clinic_id: UUID,
        rules: list[dict],
    ) -> list[AvailabilityRule]:
        await session.execute(
            delete(AvailabilityRule).where(
                AvailabilityRule.professional_id == professional_id,
                AvailabilityRule.clinic_id == clinic_id,
            )
        )
        new_rules = []
        for rule in rules:
            obj = AvailabilityRule(
                clinic_id=clinic_id, professional_id=professional_id, **rule
            )
            session.add(obj)
            new_rules.append(obj)
        await session.flush()
        return new_rules


class AvailabilityBlockRepository(BaseRepository[AvailabilityBlock]):
    model = AvailabilityBlock

    async def list_for_professional(
        self,
        session: AsyncSession,
        professional_id: UUID,
        clinic_id: UUID,
    ) -> list[AvailabilityBlock]:
        result = await session.execute(
            select(AvailabilityBlock)
            .where(
                AvailabilityBlock.professional_id == professional_id,
                AvailabilityBlock.clinic_id == clinic_id,
            )
            .order_by(AvailabilityBlock.starts_at)
        )
        return list(result.scalars().all())


    async def list_for_clinic_period(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        professional_id: UUID | None = None,
        date_from_dt: datetime | None = None,
        date_to_dt: datetime | None = None,
    ) -> list[AvailabilityBlock]:
        stmt = select(AvailabilityBlock).where(AvailabilityBlock.clinic_id == clinic_id)
        if professional_id is not None:
            stmt = stmt.where(
                or_(
                    AvailabilityBlock.professional_id == professional_id,
                    AvailabilityBlock.professional_id.is_(None),
                )
            )
        if date_from_dt is not None:
            stmt = stmt.where(AvailabilityBlock.ends_at > date_from_dt)
        if date_to_dt is not None:
            stmt = stmt.where(AvailabilityBlock.starts_at < date_to_dt)
        stmt = stmt.order_by(AvailabilityBlock.starts_at)
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def find_overlapping_appointments(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        professional_id: UUID | None,
        starts_at: datetime,
        ends_at: datetime,
    ) -> list:
        from app.models.appointment import Appointment, AppointmentStatus

        stmt = select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.status.in_([AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED]),
            Appointment.starts_at < ends_at,
            Appointment.ends_at > starts_at,
        )
        if professional_id is not None:
            stmt = stmt.where(Appointment.professional_id == professional_id)
        result = await session.execute(stmt)
        return list(result.scalars().all())


availability_rule_repo = AvailabilityRuleRepository()
availability_block_repo = AvailabilityBlockRepository()
