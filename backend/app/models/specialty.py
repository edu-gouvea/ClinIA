"""Modelo Specialty."""

from sqlalchemy import Boolean, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class Specialty(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "specialties"
    __table_args__ = (UniqueConstraint("clinic_id", "name", name="uq_specialties_clinic_id_name"),)

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
