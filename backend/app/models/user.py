"""Modelo User e enum UserRole."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import UUID, Boolean, ForeignKey, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin


class UserRole(StrEnum):
    SUPERADMIN = "superadmin"
    ADMIN = "admin"
    ATTENDANT = "attendant"
    PROFESSIONAL = "professional"


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"

    clinic_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clinics.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    last_login_at: Mapped[datetime | None] = mapped_column(nullable=True)
