"""Schemas para Specialty."""

import uuid

from pydantic import Field

from app.schemas.base import APISchema


class SpecialtyOut(APISchema):
    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool


class SpecialtyCreate(APISchema):
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = None


class SpecialtyUpdate(APISchema):
    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = None
    is_active: bool | None = None
