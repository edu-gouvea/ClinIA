"""Contratos de entrada da API (camelCase, datas e horas na hora de parede da clínica)."""

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, str_max_length=10_000)


class LoginIn(ApiModel):
    email: str
    password: str
    clinic: str | None = None


class RefreshIn(ApiModel):
    refresh_token: str


class WeekSlotIn(ApiModel):
    day: int
    start: Time
    end: Time


class AppointmentIn(ApiModel):
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    specialty: str
    date: date
    start: Time
    duration: int
    status: str = "agendada"


class AppointmentStatusIn(ApiModel):
    status: str
    reason: str | None = None


class PatientIn(ApiModel):
    name: str
    phone: str
    insurance: str = ""
    notes: str = ""
    allow_shared_phone: bool = False


class ProfessionalIn(ApiModel):
    name: str
    specialties: list[str]
    active: bool = True
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")] = "#2563eb"
    availability: list[WeekSlotIn] = Field(default_factory=list)


class ClinicIn(ApiModel):
    name: str
    address: str
    phone: str
    timezone: str
    insurance: list[str]
    specialties: list[str]
    hours: list[WeekSlotIn]


class BlockIn(ApiModel):
    professional_id: uuid.UUID
    date: date
    start: Time
    end: Time
    reason: str


class KnowledgeIn(ApiModel):
    title: str
    category: str
    content: str
    archived: bool = False


class MessageIn(ApiModel):
    text: str
    message_id: str


class AssistantIn(ApiModel):
    question: str
    context: str = ""
    period: str = ""
    conversation_id: uuid.UUID | None = None


class Created(ApiModel):
    id: str
    status: Literal["ok"] = "ok"
