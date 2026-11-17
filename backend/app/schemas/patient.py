"""Schemas de paciente."""

import uuid
from datetime import date, datetime

import phonenumbers
from pydantic import EmailStr, field_validator

from app.schemas.base import APISchema


def _normalize_phone(v: str) -> str:
    try:
        parsed = phonenumbers.parse(v, "BR")
        if not phonenumbers.is_valid_number(parsed):
            msg = "Telefone inválido."
            raise ValueError(msg)
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException as exc:
        msg = "Telefone inválido."
        raise ValueError(msg) from exc


class PatientCreate(APISchema):
    name: str
    phone: str
    birth_date: date | None = None
    email: EmailStr | None = None
    notes: str | None = None

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, v: str) -> str:
        return _normalize_phone(v)

    @field_validator("birth_date")
    @classmethod
    def _not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            msg = "Data de nascimento não pode ser no futuro."
            raise ValueError(msg)
        return v


class PatientUpdate(APISchema):
    name: str | None = None
    birth_date: date | None = None
    email: EmailStr | None = None
    notes: str | None = None

    @field_validator("birth_date")
    @classmethod
    def _not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            msg = "Data de nascimento não pode ser no futuro."
            raise ValueError(msg)
        return v


class PatientOut(APISchema):
    id: uuid.UUID
    clinic_id: uuid.UUID
    name: str
    phone: str
    birth_date: date | None
    email: str | None
    notes: str | None
    privacy_notice_sent_at: datetime | None
    created_at: datetime | None
