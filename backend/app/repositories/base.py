"""Repositório genérico assíncrono com clinic_id obrigatório."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base


class BaseRepository[ModelT: Base]:
    model: type[ModelT]

    async def get(
        self,
        session: AsyncSession,
        id: UUID,
        clinic_id: UUID,
    ) -> ModelT | None:
        result = await session.execute(
            select(self.model).where(
                self.model.id == id,  # type: ignore[attr-defined]
                self.model.clinic_id == clinic_id,  # type: ignore[attr-defined]
            )
        )
        return result.scalar_one_or_none()

    async def list(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        include_inactive: bool = False,
        **filters: Any,
    ) -> tuple[list[ModelT], int]:
        q = select(self.model).where(
            self.model.clinic_id == clinic_id  # type: ignore[attr-defined]
        )
        if not include_inactive and hasattr(self.model, "is_active"):
            q = q.where(self.model.is_active.is_(True))  # type: ignore[attr-defined]
        for key, value in filters.items():
            if value is not None:
                col = getattr(self.model, key, None)
                if col is not None:
                    q = q.where(col == value)

        count_q = select(func.count()).select_from(q.subquery())
        total: int = (await session.execute(count_q)).scalar_one()

        q = q.order_by(self.model.created_at.desc())  # type: ignore[attr-defined]
        q = q.offset((page - 1) * page_size).limit(page_size)
        rows = (await session.execute(q)).scalars().all()
        return list(rows), total

    async def create(self, session: AsyncSession, data: dict[str, Any]) -> ModelT:
        obj = self.model(**data)
        session.add(obj)
        await session.flush()
        await session.refresh(obj)
        return obj

    async def update(
        self,
        session: AsyncSession,
        id: UUID,
        clinic_id: UUID,
        data: dict[str, Any],
    ) -> ModelT | None:
        obj = await self.get(session, id, clinic_id)
        if obj is None:
            return None
        for key, value in data.items():
            setattr(obj, key, value)
        await session.flush()
        return obj

    async def deactivate(
        self,
        session: AsyncSession,
        id: UUID,
        clinic_id: UUID,
    ) -> ModelT | None:
        """Desativa o registro (is_active = False). Só use em modelos que têm is_active."""
        obj = await self.get(session, id, clinic_id)
        if obj is None:
            return None
        obj.is_active = False  # type: ignore[attr-defined]
        await session.flush()
        return obj
