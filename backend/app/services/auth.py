"""Serviço de autenticação — login e refresh."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

import jwt
from sqlalchemy import select

from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.models.user import User
from app.repositories.user import user_repo

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.config import Settings


async def login(
    session: AsyncSession,
    email: str,
    password: str,
    settings: Settings,
) -> tuple[User, str, str]:
    user = await user_repo.get_by_email(session, email)
    if user is None or not user.password_hash or not verify_password(password, user.password_hash):
        raise UnauthorizedError("Credenciais inválidas.")
    if not user.is_active:
        raise ForbiddenError("Usuário inativo.")
    user.last_login_at = datetime.now(UTC)
    await session.flush()
    return user, create_access_token(user, settings), create_refresh_token(user, settings)


async def _get_user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def refresh(
    session: AsyncSession,
    refresh_token_str: str,
    settings: Settings,
) -> tuple[User, str, str]:
    try:
        payload = decode_token(refresh_token_str, settings)
    except jwt.ExpiredSignatureError as e:
        raise UnauthorizedError("Token expirado.") from e
    except jwt.InvalidTokenError as e:
        raise UnauthorizedError("Token inválido.") from e
    if payload.get("type") != "refresh":
        raise UnauthorizedError("Token inválido.")
    try:
        user_id = UUID(payload["sub"])
    except (KeyError, ValueError) as e:
        raise UnauthorizedError("Token inválido.") from e
    user = await _get_user_by_id(session, user_id)
    if user is None:
        raise UnauthorizedError("Token inválido.")
    if not user.is_active:
        raise ForbiddenError("Usuário inativo.")
    return user, create_access_token(user, settings), create_refresh_token(user, settings)
