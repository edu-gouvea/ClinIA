"""Schemas para Insurance."""

import uuid

from pydantic import Field

from app.schemas.base import APISchema


class InsuranceOut(APISchema):
    id: uuid.UUID
    name: str
    is_active: bool


class InsuranceCreate(APISchema):
    name: str = Field(..., min_length=1, max_length=100)


class InsuranceUpdate(APISchema):
    name: str | None = Field(None, min_length=1, max_length=100)
    is_active: bool | None = None
