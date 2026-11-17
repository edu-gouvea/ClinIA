"""Schemas de agendamento."""

import uuid
from datetime import datetime

from app.schemas.base import APISchema


class AppointmentCreate(APISchema):
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    specialty_id: uuid.UUID
    starts_at: datetime
    payment_type: str
    insurance_id: uuid.UUID | None = None
    notes: str | None = None
    source: str = "dashboard"


class ActionReason(APISchema):
    reason: str | None = None


class ActionNotes(APISchema):
    notes: str | None = None


class RescheduleRequest(APISchema):
    starts_at: datetime
    reason: str | None = None


class RescheduledFromRef(APISchema):
    id: uuid.UUID
    starts_at: datetime


class AppointmentOut(APISchema):
    id: uuid.UUID
    clinic_id: uuid.UUID
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    specialty_id: uuid.UUID
    specialty_name: str
    starts_at: datetime
    ends_at: datetime
    status: str
    payment_type: str
    insurance_id: uuid.UUID | None
    source: str
    rescheduled_from_id: uuid.UUID | None
    cancellation_reason: str | None
    notes: str | None
    created_at: datetime | None
