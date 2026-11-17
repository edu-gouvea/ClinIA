"""Modelo Patient."""

from datetime import date, datetime

from sqlalchemy import Date, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class Patient(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "patients"
    __table_args__ = (UniqueConstraint("clinic_id", "phone", name="uq_patients_clinic_id_phone"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    privacy_notice_sent_at: Mapped[datetime | None] = mapped_column(nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(nullable=True)
