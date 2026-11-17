"""Serviço de auditoria — grava ações em audit_logs."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.audit import audit_repo


async def record(
    session: AsyncSession,
    *,
    clinic_id: UUID | None,
    actor_type: str,
    actor_user_id: UUID | None = None,
    action: str,
    entity_type: str,
    entity_id: UUID,
    data: dict[str, Any] | None = None,
) -> None:
    if clinic_id is None:
        return
    await audit_repo.log(
        session,
        clinic_id=clinic_id,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        data=data,
    )
