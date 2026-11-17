"""Schemas de autenticação."""

import uuid
from datetime import datetime

from app.schemas.base import APISchema


class LoginRequest(APISchema):
    email: str
    password: str


class RefreshRequest(APISchema):
    refresh_token: str


class TokenUser(APISchema):
    id: uuid.UUID
    name: str
    email: str
    role: str
    clinic_id: uuid.UUID | None


class TokenResponse(APISchema):
    access_token: str
    refresh_token: str
    expires_in: int
    user: TokenUser


class MeResponse(APISchema):
    id: uuid.UUID
    name: str
    email: str
    role: str
    clinic_id: uuid.UUID | None
    is_active: bool
    last_login_at: datetime | None
