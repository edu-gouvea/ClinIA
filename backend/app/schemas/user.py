"""Schemas de usuário."""

import uuid
from datetime import datetime

from pydantic import field_validator

from app.schemas.base import APISchema


class UserOut(APISchema):
    id: uuid.UUID
    name: str
    email: str
    role: str
    is_active: bool
    last_login_at: datetime | None
    clinic_id: uuid.UUID | None


class UserListItem(APISchema):
    id: uuid.UUID
    name: str
    email: str
    role: str
    is_active: bool
    last_login_at: datetime | None


class UserCreate(APISchema):
    name: str
    email: str
    password: str
    role: str
    professional_id: uuid.UUID | None = None

    @field_validator("role")
    @classmethod
    def _no_superadmin(cls, v: str) -> str:
        if v == "superadmin":
            msg = "Não é permitido criar usuário superadmin por este endpoint."
            raise ValueError(msg)
        return v

    @field_validator("password")
    @classmethod
    def _pwd_min_length(cls, v: str) -> str:
        if len(v) < 8:
            msg = "Senha deve ter no mínimo 8 caracteres."
            raise ValueError(msg)
        return v


class UserUpdate(APISchema):
    name: str | None = None
    email: str | None = None
    password: str | None = None

    @field_validator("password")
    @classmethod
    def _pwd_min_length(cls, v: str | None) -> str | None:
        if v is not None and len(v) < 8:
            msg = "Senha deve ter no mínimo 8 caracteres."
            raise ValueError(msg)
        return v
