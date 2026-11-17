"""Hashing de senha e geração/validação de JWT."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.models.user import User

_hasher = PasswordHash([Argon2Hasher()])


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return _hasher.verify(plain, hashed)


def _build_token(user: User, token_type: str, expires_delta: timedelta, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "clinic_id": str(user.clinic_id) if user.clinic_id else None,
        "role": user.role,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def create_access_token(user: User, settings: Settings) -> str:
    return _build_token(
        user, "access", timedelta(minutes=settings.jwt_access_minutes), settings
    )


def create_refresh_token(user: User, settings: Settings) -> str:
    return _build_token(
        user, "refresh", timedelta(days=settings.jwt_refresh_days), settings
    )


def decode_token(token: str, settings: Settings) -> dict[str, Any]:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
