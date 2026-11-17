"""Rotas de usuários."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, require_roles
from app.core.errors import BusinessRuleError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.models.professional import Professional
from app.models.user import User, UserRole
from app.repositories.user import user_repo
from app.schemas.base import APISchema
from app.schemas.user import UserCreate, UserListItem, UserOut, UserUpdate
from app.services import audit

router = APIRouter(tags=["users"])


class PaginatedUsers(APISchema):
    items: list[UserListItem]
    total: int
    page: int
    page_size: int


@router.get("/users", response_model=PaginatedUsers)
async def list_users(
    q: str | None = Query(None),
    role: str | None = Query(None),
    is_active: bool | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(UserRole.ADMIN),
    session: AsyncSession = Depends(get_db),
) -> PaginatedUsers:
    items, total = await user_repo.list_for_clinic(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        q=q,
        role=role,
        is_active=is_active,
    )
    return PaginatedUsers(
        items=[UserListItem.model_validate(u) for u in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreate,
    admin: User = require_roles(UserRole.ADMIN),
    session: AsyncSession = Depends(get_db),
) -> UserOut:
    if await user_repo.get_by_email(session, body.email):
        raise ConflictError("E-mail já cadastrado.", details={"field": "email"})

    if body.role == UserRole.PROFESSIONAL and body.professional_id is None:
        raise BusinessRuleError("professional_id obrigatório para usuário com role 'professional'.")

    new_user = await user_repo.create(
        session,
        {
            "clinic_id": admin.clinic_id,
            "name": body.name,
            "email": body.email,
            "password_hash": hash_password(body.password),
            "role": body.role,
        },
    )

    if body.role == UserRole.PROFESSIONAL and body.professional_id is not None:
        result = await session.execute(
            select(Professional).where(
                Professional.id == body.professional_id,
                Professional.clinic_id == admin.clinic_id,
            )
        )
        professional = result.scalar_one_or_none()
        if professional is None:
            raise NotFoundError("Profissional não encontrado na clínica.")
        professional.user_id = new_user.id
        await session.flush()

    await audit.record(
        session,
        clinic_id=admin.clinic_id,
        actor_type="user",
        actor_user_id=admin.id,
        action="user.created",
        entity_type="user",
        entity_id=new_user.id,
        data={"email": new_user.email, "role": new_user.role},
    )
    return UserOut.model_validate(new_user)


@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserOut:
    if current_user.role == UserRole.ADMIN:
        target = await user_repo.get_for_clinic(session, user_id, current_user.clinic_id)  # type: ignore[arg-type]
    elif current_user.id == user_id:
        target = current_user
    else:
        raise ForbiddenError()
    if target is None:
        raise NotFoundError()
    return UserOut.model_validate(target)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserOut:
    if current_user.role == UserRole.ADMIN:
        target = await user_repo.get_for_clinic(session, user_id, current_user.clinic_id)  # type: ignore[arg-type]
    elif current_user.id == user_id:
        target = current_user
    else:
        raise ForbiddenError()
    if target is None:
        raise NotFoundError()

    update_data: dict = {}
    if body.name is not None:
        update_data["name"] = body.name
    if body.email is not None:
        existing = await user_repo.get_by_email(session, body.email)
        if existing and existing.id != target.id:
            raise ConflictError("E-mail já cadastrado.", details={"field": "email"})
        update_data["email"] = body.email
    if body.password is not None:
        update_data["password_hash"] = hash_password(body.password)

    for k, v in update_data.items():
        setattr(target, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=target.clinic_id,
            actor_type="user",
            actor_user_id=current_user.id,
            action="user.updated",
            entity_type="user",
            entity_id=target.id,
            data={k: v for k, v in update_data.items() if k != "password_hash"},
        )
    return UserOut.model_validate(target)


@router.delete("/users/{user_id}", status_code=204)
async def deactivate_user(
    user_id: uuid.UUID,
    admin: User = require_roles(UserRole.ADMIN),
    session: AsyncSession = Depends(get_db),
) -> None:
    if admin.id == user_id:
        raise BusinessRuleError("Admin não pode desativar a si mesmo.")
    target = await user_repo.get_for_clinic(session, user_id, admin.clinic_id)  # type: ignore[arg-type]
    if target is None:
        raise NotFoundError()
    target.is_active = False
    await session.flush()
    await audit.record(
        session,
        clinic_id=admin.clinic_id,
        actor_type="user",
        actor_user_id=admin.id,
        action="user.deactivated",
        entity_type="user",
        entity_id=target.id,
        data={"email": target.email},
    )
