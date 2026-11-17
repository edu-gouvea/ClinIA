"""Dependências compartilhadas das rotas FastAPI."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING
from uuid import UUID

import jwt
from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import decode_token
from app.models.user import User, UserRole

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Re-exporta para rotas que precisam apenas do get_db
__all__ = ["get_db", "get_current_user", "require_roles", "get_clinic_scope"]

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None:
        raise UnauthorizedError()
    try:
        payload = decode_token(credentials.credentials, settings)
    except jwt.ExpiredSignatureError as e:
        raise UnauthorizedError("Token expirado.") from e
    except jwt.InvalidTokenError as e:
        raise UnauthorizedError("Token inválido.") from e
    if payload.get("type") != "access":
        raise UnauthorizedError("Token inválido.")
    try:
        user_id = UUID(payload["sub"])
    except (KeyError, ValueError) as e:
        raise UnauthorizedError("Token inválido.") from e
    user = await session.get(User, user_id)
    if user is None:
        raise UnauthorizedError("Token inválido.")
    if not user.is_active:
        raise ForbiddenError("Usuário inativo.")
    return user


def require_roles(*roles: UserRole) -> User:
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ForbiddenError()
        return user

    return Depends(_dep)  # type: ignore[return-value]


async def get_clinic_scope(
    request: Request,
    user: User = Depends(get_current_user),
) -> uuid.UUID:
    if user.role == UserRole.SUPERADMIN:
        header = request.headers.get("X-Clinic-Id")
        if not header:
            raise ForbiddenError("Header X-Clinic-Id obrigatório para superadmin.")
        try:
            return UUID(header)
        except ValueError as e:
            raise ForbiddenError("X-Clinic-Id inválido.") from e
    if user.clinic_id is None:
        raise ForbiddenError("Usuário sem clínica associada.")
    return user.clinic_id
