"""Rotas de profissionais."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.models.professional import Professional
from app.models.user import User, UserRole
from app.repositories.professional import professional_repo
from app.repositories.specialty import specialty_repo
from app.schemas.base import APISchema
from app.schemas.professional import (
    ProfessionalCreate,
    ProfessionalOut,
    ProfessionalUpdate,
    SpecialtyIdsBody,
)
from app.services import audit

router = APIRouter(tags=["professionals"])

_READERS = (UserRole.ADMIN, UserRole.ATTENDANT)
_WRITERS = (UserRole.ADMIN,)


class PaginatedProfessionals(APISchema):
    items: list[ProfessionalOut]
    total: int
    page: int
    page_size: int


@router.get("/professionals", response_model=PaginatedProfessionals)
async def list_professionals(
    q: str | None = Query(None),
    specialty_id: uuid.UUID | None = Query(None),
    is_active: bool = Query(True),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> PaginatedProfessionals:
    items, total = await professional_repo.list_with_filters(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        q=q,
        specialty_id=specialty_id,
        include_inactive=not is_active,
    )
    return PaginatedProfessionals(
        items=[ProfessionalOut.model_validate(p) for p in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/professionals", response_model=ProfessionalOut, status_code=201)
async def create_professional(
    body: ProfessionalCreate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> ProfessionalOut:
    if body.user_id is not None:
        result = await session.execute(
            select(Professional).where(Professional.user_id == body.user_id)
        )
        if result.scalar_one_or_none() is not None:
            raise ConflictError("user_id já vinculado a outro profissional.")

    create_data = body.model_dump(exclude={"specialty_ids"}, exclude_none=False)
    create_data["clinic_id"] = user.clinic_id
    # exclude user_id if None to let DB default
    if create_data.get("user_id") is None:
        create_data.pop("user_id", None)

    professional = await professional_repo.create(session, create_data)

    if body.specialty_ids:
        # Validate all specialty_ids belong to this clinic
        for sid in body.specialty_ids:
            sp = await specialty_repo.get(
                session, id=sid, clinic_id=user.clinic_id  # type: ignore[arg-type]
            )
            if sp is None:
                raise NotFoundError(f"Especialidade {sid} não encontrada na clínica.")
        await professional_repo.set_specialties(session, professional.id, body.specialty_ids)

    await session.refresh(professional)
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="professional.created",
        entity_type="professional",
        entity_id=professional.id,
        data={"name": professional.name},
    )
    return ProfessionalOut.model_validate(professional)


@router.get("/professionals/{professional_id}", response_model=ProfessionalOut)
async def get_professional(
    professional_id: uuid.UUID,
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> ProfessionalOut:
    professional = await professional_repo.get(
        session, id=professional_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if professional is None:
        raise NotFoundError()
    return ProfessionalOut.model_validate(professional)


@router.patch("/professionals/{professional_id}", response_model=ProfessionalOut)
async def update_professional(
    professional_id: uuid.UUID,
    body: ProfessionalUpdate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> ProfessionalOut:
    professional = await professional_repo.get(
        session, id=professional_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if professional is None:
        raise NotFoundError()

    update_data = body.model_dump(exclude_unset=True)

    if "user_id" in update_data and update_data["user_id"] is not None:
        result = await session.execute(
            select(Professional).where(
                Professional.user_id == update_data["user_id"],
                Professional.id != professional_id,
            )
        )
        if result.scalar_one_or_none() is not None:
            raise ConflictError("user_id já vinculado a outro profissional.")

    for k, v in update_data.items():
        setattr(professional, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=user.clinic_id,
            actor_type="user",
            actor_user_id=user.id,
            action="professional.updated",
            entity_type="professional",
            entity_id=professional.id,
            data={k: v for k, v in update_data.items() if k != "user_id"},
        )
    return ProfessionalOut.model_validate(professional)


@router.delete("/professionals/{professional_id}", status_code=204)
async def deactivate_professional(
    professional_id: uuid.UUID,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> None:
    professional = await professional_repo.get(
        session, id=professional_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if professional is None:
        raise NotFoundError()

    future_appts = await professional_repo.get_future_active_appointments(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        professional_id=professional_id,
    )
    if future_appts:
        raise ConflictError(
            "Profissional possui agendamentos futuros pendentes ou confirmados.",
            details={
                "appointments": [
                    {
                        "id": str(a.id),
                        "startsAt": a.starts_at.isoformat(),
                        "status": a.status,
                    }
                    for a in future_appts
                ]
            },
        )

    professional.is_active = False
    await session.flush()
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="professional.deactivated",
        entity_type="professional",
        entity_id=professional_id,
        data={},
    )


@router.put("/professionals/{professional_id}/specialties", response_model=ProfessionalOut)
async def set_professional_specialties(
    professional_id: uuid.UUID,
    body: SpecialtyIdsBody,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> ProfessionalOut:
    professional = await professional_repo.get(
        session, id=professional_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if professional is None:
        raise NotFoundError()

    for sid in body.specialty_ids:
        sp = await specialty_repo.get(
            session, id=sid, clinic_id=user.clinic_id  # type: ignore[arg-type]
        )
        if sp is None:
            raise NotFoundError(f"Especialidade {sid} não encontrada na clínica.")

    await professional_repo.set_specialties(session, professional_id, body.specialty_ids)
    await session.refresh(professional)
    return ProfessionalOut.model_validate(professional)
