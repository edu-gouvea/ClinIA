"""Rotas de especialidades."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.models.user import User, UserRole
from app.repositories.specialty import specialty_repo
from app.schemas.base import APISchema
from app.schemas.specialty import SpecialtyCreate, SpecialtyOut, SpecialtyUpdate
from app.services import audit

router = APIRouter(tags=["specialties"])

_READERS = (UserRole.ADMIN, UserRole.ATTENDANT, UserRole.PROFESSIONAL)
_WRITERS = (UserRole.ADMIN,)


class PaginatedSpecialties(APISchema):
    items: list[SpecialtyOut]
    total: int
    page: int
    page_size: int


@router.get("/specialties", response_model=PaginatedSpecialties)
async def list_specialties(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    include_inactive: bool = Query(False),
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> PaginatedSpecialties:
    items, total = await specialty_repo.list_by_name(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        include_inactive=include_inactive,
    )
    return PaginatedSpecialties(
        items=[SpecialtyOut.model_validate(s) for s in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/specialties", response_model=SpecialtyOut, status_code=201)
async def create_specialty(
    body: SpecialtyCreate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> SpecialtyOut:
    existing = await specialty_repo.get_by_name(
        session, clinic_id=user.clinic_id, name=body.name  # type: ignore[arg-type]
    )
    if existing:
        raise ConflictError(
            f"Especialidade '{body.name}' já existe.",
            details={"existingId": str(existing.id)},
        )
    specialty = await specialty_repo.create(
        session,
        {"clinic_id": user.clinic_id, "name": body.name, "description": body.description},
    )
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="specialty.created",
        entity_type="specialty",
        entity_id=specialty.id,
        data={"name": specialty.name},
    )
    return SpecialtyOut.model_validate(specialty)


@router.get("/specialties/{specialty_id}", response_model=SpecialtyOut)
async def get_specialty(
    specialty_id: uuid.UUID,
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> SpecialtyOut:
    specialty = await specialty_repo.get(
        session, id=specialty_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if specialty is None:
        raise NotFoundError()
    return SpecialtyOut.model_validate(specialty)


@router.patch("/specialties/{specialty_id}", response_model=SpecialtyOut)
async def update_specialty(
    specialty_id: uuid.UUID,
    body: SpecialtyUpdate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> SpecialtyOut:
    specialty = await specialty_repo.get(
        session, id=specialty_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if specialty is None:
        raise NotFoundError()

    update_data = body.model_dump(exclude_unset=True)
    if "name" in update_data:
        existing = await specialty_repo.get_by_name(
            session, clinic_id=user.clinic_id, name=update_data["name"]  # type: ignore[arg-type]
        )
        if existing and existing.id != specialty_id:
            raise ConflictError(
                f"Especialidade '{update_data['name']}' já existe.",
                details={"existingId": str(existing.id)},
            )

    for k, v in update_data.items():
        setattr(specialty, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=user.clinic_id,
            actor_type="user",
            actor_user_id=user.id,
            action="specialty.updated",
            entity_type="specialty",
            entity_id=specialty.id,
            data=update_data,
        )
    return SpecialtyOut.model_validate(specialty)


@router.delete("/specialties/{specialty_id}", status_code=204)
async def deactivate_specialty(
    specialty_id: uuid.UUID,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> None:
    specialty = await specialty_repo.deactivate(
        session, id=specialty_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if specialty is None:
        raise NotFoundError()
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="specialty.deactivated",
        entity_type="specialty",
        entity_id=specialty_id,
        data={},
    )
