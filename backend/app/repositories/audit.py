"""Repositório para AuditLog — somente leitura e criação (imutável)."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.repositories.base import BaseRepository


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog

    async def log(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        actor_type: str,
        action: str,
        entity_type: str,
        entity_id: UUID,
        data: dict[str, Any] | None = None,
        actor_user_id: UUID | None = None,
    ) -> AuditLog:
        return await self.create(
            session,
            {
                "clinic_id": clinic_id,
                "actor_type": actor_type,
                "actor_user_id": actor_user_id,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "data": data or {},
            },
        )


audit_repo = AuditLogRepository()
