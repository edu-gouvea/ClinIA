"""Autenticação: login por e-mail e senha, renovação e identidade atual."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.core.errors import UnauthorizedError, ValidationError
from app.core.security import create_token, decode_token, verify_password
from app.models import Clinic, User
from app.repositories import catalog as catalog_repo

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.config import Settings

INVALID = "E-mail ou senha incorretos."


@dataclass
class Tokens:
    access: str
    refresh: str
    user: User


def _issue(settings: Settings, user: User) -> Tokens:
    return Tokens(
        create_token(settings, "access", user.id, user.clinic_id),
        create_token(settings, "refresh", user.id, user.clinic_id),
        user,
    )


async def login(session: AsyncSession, settings: Settings, email: str, password: str, clinic: str | None) -> Tokens:
    """Roda na conexão do proprietário: a clínica só é conhecida depois de achar o usuário."""
    candidates = await catalog_repo.users_by_email(session, email)
    if clinic:
        clinic_id = await session.scalar(select(Clinic.id).where(Clinic.slug == clinic.strip().lower()))
        candidates = [user for user in candidates if user.clinic_id == clinic_id]
    matches = [user for user in candidates if verify_password(password, user.password_hash)]
    if not matches:
        raise UnauthorizedError(INVALID)
    if len(matches) > 1:
        raise ValidationError("Este e-mail pertence a mais de uma clínica. Informe a clínica.", "clinic")
    user = matches[0]
    user.last_login_at = datetime.now(UTC)
    await session.flush()
    return _issue(settings, user)


async def refresh(session: AsyncSession, settings: Settings, refresh_token: str) -> Tokens:
    claims = decode_token(settings, refresh_token, "refresh")
    user = await catalog_repo.get_user(session, claims.clinic_id, claims.user_id)
    if not user or not user.active:
        raise UnauthorizedError("Sessão inválida ou expirada. Entre novamente.")
    return _issue(settings, user)
