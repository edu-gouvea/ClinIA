"""Hashing de senha (argon2) e tokens JWT."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.errors import UnauthorizedError

ALGORITHM = "HS256"
TokenKind = Literal["access", "refresh"]

_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """``password_hash`` nulo significa login não habilitado."""
    if not password_hash:
        return False
    return _hasher.verify(password, password_hash)


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    clinic_id: uuid.UUID
    kind: TokenKind


def create_token(settings: Settings, kind: TokenKind, user_id: uuid.UUID, clinic_id: uuid.UUID) -> str:
    lifetime = (
        timedelta(minutes=settings.jwt_access_minutes)
        if kind == "access"
        else timedelta(days=settings.jwt_refresh_days)
    )
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "clinic": str(clinic_id), "kind": kind, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(settings: Settings, token: str, kind: TokenKind) -> TokenClaims:
    try:
        claims = jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=[ALGORITHM])
        if claims.get("kind") != kind:
            raise jwt.InvalidTokenError("wrong kind")
        return TokenClaims(uuid.UUID(claims["sub"]), uuid.UUID(claims["clinic"]), kind)
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise UnauthorizedError("Sessão inválida ou expirada. Entre novamente.") from exc
