"""Schemas de paciente."""

import uuid
from datetime import date, datetime

import phonenumbers
from pydantic import EmailStr, Field, field_validator

from app.schemas.base import APISchema


def _normalize_phone(v: str) -> str:
    if v is None:
        return v
    try:
        parsed = phonenumbers.parse(v, "BR")
        if not phonenumbers.is_valid_number(parsed):
            raise ValueError("Telefone inválido.")
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException as e:
        raise ValueError(f"Telefone inválido: {e}") from e


class PatientCreate(APISchema):
    name: str = Field(..., min_length=1, max_length=255)
    phone: str
    birth_date: date | None = None
    email: EmailStr | None = None
    notes: str | None = None

    @field_validator("phone")
    @classmethod
    def _normalize_phone_field(cls, v: str) -> str:
        return _normalize_phone(v)

    @field_validator("birth_date")
    @classmethod
    def _birth_date_not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Data de nascimento não pode ser futura.")
        return v


class PatientUpdate(APISchema):
    name: str | None = Field(None, min_length=1, max_length=255)
    phone: str | None = None
    birth_date: date | None = None
    email: EmailStr | None = None
    notes: str | None = None

    @field_validator("phone")
    @classmethod
    def _normalize_phone_field(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _normalize_phone(v)

    @field_validator("birth_date")
    @classmethod
    def _birth_date_not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Data de nascimento não pode ser futura.")
        return v


class PatientOut(APISchema):
    id: uuid.UUID
    name: str
    phone: str
    birth_date: date | None
    email: str | None
    notes: str | None
    created_at: datetime
