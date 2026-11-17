"""Rotas de convênios."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.models.user import User, UserRole
from app.repositories.insurance import insurance_repo
from app.schemas.base import APISchema
from app.schemas.insurance import InsuranceCreate, InsuranceOut, InsuranceUpdate
from app.services import audit

router = APIRouter(tags=["insurances"])

_READERS = (UserRole.ADMIN, UserRole.ATTENDANT)
_WRITERS = (UserRole.ADMIN,)


class PaginatedInsurances(APISchema):
    items: list[InsuranceOut]
    total: int
    page: int
    page_size: int


@router.get("/insurances", response_model=PaginatedInsurances)
async def list_insurances(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    include_inactive: bool = Query(False),
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> PaginatedInsurances:
    items, total = await insurance_repo.list_by_name(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        include_inactive=include_inactive,
    )
    return PaginatedInsurances(
        items=[InsuranceOut.model_validate(i) for i in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/insurances", response_model=InsuranceOut, status_code=201)
async def create_insurance(
    body: InsuranceCreate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> InsuranceOut:
    existing = await insurance_repo.get_by_name(
        session, clinic_id=user.clinic_id, name=body.name  # type: ignore[arg-type]
    )
    if existing:
        raise ConflictError(
            f"Convênio '{body.name}' já existe.",
            details={"existingId": str(existing.id)},
        )
    insurance = await insurance_repo.create(
        session,
        {"clinic_id": user.clinic_id, "name": body.name},
    )
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="insurance.created",
        entity_type="insurance",
        entity_id=insurance.id,
        data={"name": insurance.name},
    )
    return InsuranceOut.model_validate(insurance)


@router.get("/insurances/{insurance_id}", response_model=InsuranceOut)
async def get_insurance(
    insurance_id: uuid.UUID,
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> InsuranceOut:
    insurance = await insurance_repo.get(
        session, id=insurance_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if insurance is None:
        raise NotFoundError()
    return InsuranceOut.model_validate(insurance)


@router.patch("/insurances/{insurance_id}", response_model=InsuranceOut)
async def update_insurance(
    insurance_id: uuid.UUID,
    body: InsuranceUpdate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> InsuranceOut:
    insurance = await insurance_repo.get(
        session, id=insurance_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if insurance is None:
        raise NotFoundError()

    update_data = body.model_dump(exclude_unset=True)
    if "name" in update_data:
        existing = await insurance_repo.get_by_name(
            session, clinic_id=user.clinic_id, name=update_data["name"]  # type: ignore[arg-type]
        )
        if existing and existing.id != insurance_id:
            raise ConflictError(
                f"Convênio '{update_data['name']}' já existe.",
                details={"existingId": str(existing.id)},
            )

    for k, v in update_data.items():
        setattr(insurance, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=user.clinic_id,
            actor_type="user",
            actor_user_id=user.id,
            action="insurance.updated",
            entity_type="insurance",
            entity_id=insurance.id,
            data=update_data,
        )
    return InsuranceOut.model_validate(insurance)


@router.delete("/insurances/{insurance_id}", status_code=204)
async def deactivate_insurance(
    insurance_id: uuid.UUID,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> None:
    insurance = await insurance_repo.deactivate(
        session, id=insurance_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if insurance is None:
        raise NotFoundError()
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="insurance.deactivated",
        entity_type="insurance",
        entity_id=insurance_id,
        data={},
    )
