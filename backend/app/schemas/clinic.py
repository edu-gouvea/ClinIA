"""Schemas de clínica."""

import uuid

from pydantic import field_validator

from app.schemas.base import APISchema


class ClinicSettingsSchema(APISchema):
    min_booking_notice_hours: int = 2
    min_cancel_notice_hours: int = 24
    booking_window_days: int = 30
    privacy_notice_text: str | None = None
    handoff_message_text: str | None = None


class ClinicOut(APISchema):
    id: uuid.UUID
    name: str
    slug: str
    timezone: str
    address: str | None
    phone: str | None
    is_active: bool
    settings: ClinicSettingsSchema


class ClinicCreate(APISchema):
    name: str
    slug: str
    timezone: str = "America/Sao_Paulo"
    address: str | None = None
    phone: str | None = None
    whatsapp_phone_number_id: str | None = None


class ClinicCreateWithAdmin(ClinicCreate):
    admin_name: str
    admin_email: str
    admin_password: str

    @field_validator("admin_password")
    @classmethod
    def _pwd_min_length(cls, v: str) -> str:
        if len(v) < 8:
            msg = "Senha do admin deve ter no mínimo 8 caracteres."
            raise ValueError(msg)
        return v


class ClinicUpdate(APISchema):
    name: str | None = None
    address: str | None = None
    phone: str | None = None
    settings: ClinicSettingsSchema | None = None
