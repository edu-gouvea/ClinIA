"""Rotas de clínicas."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models.user import User, UserRole
from app.repositories.clinic import clinic_repo
from app.repositories.user import user_repo
from app.schemas.base import APISchema
from app.schemas.clinic import ClinicCreateWithAdmin, ClinicOut, ClinicSettingsSchema, ClinicUpdate
from app.services import audit

router = APIRouter(tags=["clinics"])


class PaginatedClinics(APISchema):
    items: list[ClinicOut]
    total: int
    page: int
    page_size: int


@router.get("/clinics", response_model=PaginatedClinics)
async def list_clinics(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    include_inactive: bool = Query(False),
    _user: User = require_roles(UserRole.SUPERADMIN),
    session: AsyncSession = Depends(get_db),
) -> PaginatedClinics:
    items, total = await clinic_repo.list_all(
        session, page=page, page_size=page_size, include_inactive=include_inactive
    )
    return PaginatedClinics(
        items=[ClinicOut.model_validate(c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/clinics", response_model=ClinicOut, status_code=201)
async def create_clinic(
    body: ClinicCreateWithAdmin,
    _user: User = require_roles(UserRole.SUPERADMIN),
    session: AsyncSession = Depends(get_db),
) -> ClinicOut:
    if await clinic_repo.get_by_slug(session, body.slug):
        raise ConflictError(f"Slug '{body.slug}' já está em uso.")
    if await user_repo.get_by_email(session, body.admin_email):
        raise ConflictError(f"E-mail '{body.admin_email}' já cadastrado.")

    clinic_data = body.model_dump(
        exclude={"admin_name", "admin_email", "admin_password"},
        exclude_none=True,
    )
    clinic = await clinic_repo.create(session, clinic_data)

    admin = await user_repo.create(
        session,
        {
            "clinic_id": clinic.id,
            "name": body.admin_name,
            "email": body.admin_email,
            "password_hash": hash_password(body.admin_password),
            "role": UserRole.ADMIN,
        },
    )
    await audit.record(
        session,
        clinic_id=clinic.id,
        actor_type="user",
        actor_user_id=None,
        action="clinic.created",
        entity_type="clinic",
        entity_id=clinic.id,
        data={"name": clinic.name, "slug": clinic.slug},
    )
    await audit.record(
        session,
        clinic_id=clinic.id,
        actor_type="user",
        actor_user_id=None,
        action="user.created",
        entity_type="user",
        entity_id=admin.id,
        data={"email": admin.email, "role": admin.role},
    )
    return ClinicOut.model_validate(clinic)


@router.get("/clinics/me", response_model=ClinicOut)  # must be before /clinics/{id} if that existed
async def get_my_clinic(
    user: User = require_roles(UserRole.ADMIN, UserRole.ATTENDANT, UserRole.PROFESSIONAL),
    session: AsyncSession = Depends(get_db),
) -> ClinicOut:
    if user.clinic_id is None:
        raise NotFoundError()
    clinic = await clinic_repo.get(session, user.clinic_id)
    if clinic is None:
        raise NotFoundError()
    return ClinicOut.model_validate(clinic)


@router.patch("/clinics/me", response_model=ClinicOut)
async def update_my_clinic(
    body: ClinicUpdate,
    user: User = require_roles(UserRole.ADMIN),
    session: AsyncSession = Depends(get_db),
) -> ClinicOut:
    if user.clinic_id is None:
        raise NotFoundError()
    clinic = await clinic_repo.get(session, user.clinic_id)
    if clinic is None:
        raise NotFoundError()

    update_data: dict = {}
    if body.name is not None:
        update_data["name"] = body.name
    if body.address is not None:
        update_data["address"] = body.address
    if body.phone is not None:
        update_data["phone"] = body.phone
    if body.settings is not None:
        current = ClinicSettingsSchema.model_validate(clinic.settings)
        merged = current.model_copy(
            update=body.settings.model_dump(exclude_none=True)
        )
        update_data["settings"] = merged.model_dump()

    if update_data:
        for k, v in update_data.items():
            setattr(clinic, k, v)
        await session.flush()
        await audit.record(
            session,
            clinic_id=clinic.id,
            actor_type="user",
            actor_user_id=user.id,
            action="clinic.updated",
            entity_type="clinic",
            entity_id=clinic.id,
            data=update_data if "settings" not in update_data else {
                **{k: v for k, v in update_data.items() if k != "settings"},
                "settings": "updated",
            },
        )
    return ClinicOut.model_validate(clinic)
