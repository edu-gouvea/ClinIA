"""Repositório para Professional."""

from uuid import UUID

from sqlalchemy import delete, insert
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


professional_repo = ProfessionalRepository()
