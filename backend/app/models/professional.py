"""Modelos Professional e ProfessionalSpecialty."""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import UUID, Boolean, Column, ForeignKey, Integer, String, Table, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.specialty import Specialty

professional_specialties = Table(
    "professional_specialties",
    Base.metadata,
    Column(
        "professional_id",
        UUID(as_uuid=True),
        ForeignKey("professionals.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "specialty_id",
        UUID(as_uuid=True),
        ForeignKey("specialties.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Professional(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "professionals"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    registration_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    bio: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    color: Mapped[str] = mapped_column(
        String(7), nullable=False, default="#397e67", server_default=text("'#397e67'")
    )
    appointment_duration_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, server_default=text("30")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    specialties: Mapped[list["Specialty"]] = relationship(
        "Specialty",
        secondary=professional_specialties,
        lazy="selectin",
    )
