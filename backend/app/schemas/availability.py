"""Schemas para disponibilidade e horários."""

import uuid
from datetime import date, datetime, time

from pydantic import Field, field_validator

from app.schemas.base import APISchema


class AvailabilityRuleIn(APISchema):
    weekday: int = Field(..., ge=0, le=6)
    start_time: str  # "HH:MM"
    end_time: str  # "HH:MM"


class RulesBody(APISchema):
    rules: list[AvailabilityRuleIn]


class AvailabilityRuleOut(APISchema):
    id: uuid.UUID
    weekday: int
    start_time: str
    end_time: str

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def _time_to_str(cls, v: object) -> str:
        if isinstance(v, time):
            return v.strftime("%H:%M")
        return v  # type: ignore[return-value]


class RulesListOut(APISchema):
    items: list[AvailabilityRuleOut]


class BlockCreate(APISchema):
    professional_id: uuid.UUID | None = None
    reason: str | None = None
    # Formato 1: intervalo explícito
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    # Formato 2: dia inteiro
    date: date | None = None
    all_day: bool = False
    date_end: date | None = None  # para férias multi-dia


class BlockOut(APISchema):
    id: uuid.UUID
    professional_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime
    reason: str | None
    created_by_user_id: uuid.UUID


class SlotOut(APISchema):
    professional_id: uuid.UUID
    professional_name: str
    date: str  # "YYYY-MM-DD" no fuso da clínica
    start: str  # "HH:MM±HH:MM" ISO 8601 time with offset
    end: str  # "HH:MM±HH:MM"


class SlotsResponse(APISchema):
    slots: list[SlotOut]
