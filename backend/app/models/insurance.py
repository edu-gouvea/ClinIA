"""Modelo Insurance."""

from sqlalchemy import Boolean, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class Insurance(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "insurances"
    __table_args__ = (UniqueConstraint("clinic_id", "name", name="uq_insurances_clinic_id_name"),)

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
