"""Repositórios para AvailabilityRule e AvailabilityBlock."""

from uuid import UUID

from sqlalchemy import delete, select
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


availability_rule_repo = AvailabilityRuleRepository()
availability_block_repo = AvailabilityBlockRepository()
