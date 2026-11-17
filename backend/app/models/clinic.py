"""Modelo Clinic."""

from sqlalchemy import Boolean, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

_DEFAULT_SETTINGS = text(
    "'{\"min_booking_notice_hours\": 2, \"min_cancel_notice_hours\": 24,"
    " \"booking_window_days\": 30, \"privacy_notice_text\": null,"
    " \"handoff_message_text\": null}'"
)


class Clinic(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "clinics"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    timezone: Mapped[str] = mapped_column(
        String(60), nullable=False, server_default=text("'America/Sao_Paulo'")
    )
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    whatsapp_phone_number_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, unique=True
    )
    settings: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=_DEFAULT_SETTINGS
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
