"""Schemas para Professional."""

import uuid

from pydantic import Field

from app.schemas.base import APISchema


class SpecialtyRef(APISchema):
    id: uuid.UUID
    name: str


class ProfessionalOut(APISchema):
    id: uuid.UUID
    name: str
    registration_number: str | None
    bio: str | None
    color: str
    appointment_duration_minutes: int
    is_active: bool
    user_id: uuid.UUID | None
    specialties: list[SpecialtyRef]


class ProfessionalCreate(APISchema):
    name: str = Field(..., min_length=1, max_length=255)
    registration_number: str | None = None
    bio: str | None = None
    color: str = "#397e67"
    appointment_duration_minutes: int = Field(30, ge=10, le=240)
    user_id: uuid.UUID | None = None
    specialty_ids: list[uuid.UUID] = []


class ProfessionalUpdate(APISchema):
    name: str | None = Field(None, min_length=1, max_length=255)
    registration_number: str | None = None
    bio: str | None = None
    color: str | None = None
    appointment_duration_minutes: int | None = Field(None, ge=10, le=240)
    user_id: uuid.UUID | None = None


class SpecialtyIdsBody(APISchema):
    specialty_ids: list[uuid.UUID]
