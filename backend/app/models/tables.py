"""Mapeamento das tabelas do esquema ``clinia``."""

import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

_uuid_default = text("gen_random_uuid()")
_now = text("now()")


class _Row:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=_uuid_default)
    created_at: Mapped[datetime] = mapped_column(server_default=_now)


class _ClinicRow(_Row):
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.clinics.id"))


class Clinic(_Row, Base):
    __tablename__ = "clinics"
    name: Mapped[str]
    slug: Mapped[str]
    address: Mapped[str] = mapped_column(server_default="")
    phone: Mapped[str] = mapped_column(server_default="")
    timezone: Mapped[str] = mapped_column(server_default="America/Recife")
    whatsapp_phone_number_id: Mapped[str | None]


class User(_ClinicRow, Base):
    __tablename__ = "users"
    name: Mapped[str]
    email: Mapped[str]
    password_hash: Mapped[str | None]
    role: Mapped[str]
    job_title: Mapped[str] = mapped_column(server_default="")
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    last_login_at: Mapped[datetime | None]


class Patient(_ClinicRow, Base):
    __tablename__ = "patients"
    name: Mapped[str]
    phone: Mapped[str]
    insurance: Mapped[str] = mapped_column(server_default="")
    administrative_notes: Mapped[str] = mapped_column(server_default="")
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    #: Contato novo do canal: nome e convênio ainda não confirmados pelo paciente.
    registration_pending: Mapped[bool] = mapped_column(server_default=text("false"))


class Professional(_ClinicRow, Base):
    __tablename__ = "professionals"
    name: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    color: Mapped[str] = mapped_column(server_default="#2563eb")


class Specialty(_ClinicRow, Base):
    __tablename__ = "specialties"
    name: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class Insurance(_ClinicRow, Base):
    __tablename__ = "insurances"
    name: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class ClinicHour(_ClinicRow, Base):
    __tablename__ = "clinic_hours"
    weekday: Mapped[int]
    starts_at: Mapped[time]
    ends_at: Mapped[time]


class ProfessionalAvailability(_ClinicRow, Base):
    __tablename__ = "professional_availability"
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.professionals.id"))
    weekday: Mapped[int]
    starts_at: Mapped[time]
    ends_at: Mapped[time]


class ProfessionalSpecialty(Base):
    __tablename__ = "professional_specialties"
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.clinics.id"), primary_key=True)
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.professionals.id"), primary_key=True)
    specialty_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.specialties.id"), primary_key=True)
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class AvailabilitySnapshot(Base):
    """Disponibilidade efetiva de um dia já encerrado: lista de ``{"start", "end"}`` (HH:MM)."""

    __tablename__ = "availability_snapshots"
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.clinics.id"), primary_key=True)
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.professionals.id"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    intervals: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=_now)


class CalendarEntry(_ClinicRow, Base):
    """Consultas (``kind='appointment'``) e bloqueios (``kind='block'``) na mesma agenda."""

    __tablename__ = "calendar_entries"
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.professionals.id"))
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.patients.id"))
    specialty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.specialties.id"))
    kind: Mapped[str]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str]
    reason: Mapped[str] = mapped_column(server_default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))


class Conversation(_ClinicRow, Base):
    __tablename__ = "conversations"
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.patients.id"))
    status: Mapped[str] = mapped_column(server_default="ia")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))
    channel: Mapped[str] = mapped_column(server_default="whatsapp")
    contact_phone: Mapped[str | None]


class ConversationSession(_ClinicRow, Base):
    __tablename__ = "conversation_sessions"
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.conversations.id"))
    opened_at: Mapped[datetime] = mapped_column(server_default=_now)
    closed_at: Mapped[datetime | None]


class Message(_ClinicRow, Base):
    __tablename__ = "messages"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.conversation_sessions.id"))
    author: Mapped[str]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))
    body: Mapped[str]
    delivery: Mapped[str] = mapped_column(server_default="pendente")
    external_id: Mapped[str | None]
    idempotency_key: Mapped[str]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))


class HumanHandoff(_ClinicRow, Base):
    __tablename__ = "human_handoffs"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.conversation_sessions.id"))
    reason: Mapped[str]
    requested_at: Mapped[datetime] = mapped_column(server_default=_now)
    claimed_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))


class KnowledgeDocument(_ClinicRow, Base):
    __tablename__ = "knowledge_documents"
    title: Mapped[str]
    category: Mapped[str] = mapped_column(server_default="FAQ")
    content: Mapped[str]
    archived: Mapped[bool] = mapped_column(server_default=text("false"))


class AuditEvent(_ClinicRow, Base):
    """Somente acréscimo: UPDATE/DELETE são recusados por trigger."""

    __tablename__ = "audit_events"
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))
    event_type: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class AssistantEntry(_ClinicRow, Base):
    __tablename__ = "assistant_entries"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinia.users.id"))
    question: Mapped[str]
    answer: Mapped[str]
    context: Mapped[str] = mapped_column(server_default="")
    period: Mapped[str] = mapped_column(server_default="")
    links: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))


class AiRun(_ClinicRow, Base):
    """Execução de um agente de IA: ferramentas chamadas e desfecho, sem texto de mensagem."""

    __tablename__ = "ai_runs"
    agent: Mapped[str]
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.conversation_sessions.id"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinia.users.id"))
    provider: Mapped[str]
    model: Mapped[str] = mapped_column(server_default="")
    tool_calls: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    outcome: Mapped[str]
    error: Mapped[str | None]
    latency_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]


class ChannelMessage(Base):
    """Idempotência do webhook e status de entrega; sem ``clinic_id`` (chega antes da clínica)."""

    __tablename__ = "channel_messages"
    channel: Mapped[str] = mapped_column(primary_key=True)
    direction: Mapped[str] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(primary_key=True)
    phone: Mapped[str | None]
    status: Mapped[str | None]
    occurred_at: Mapped[datetime] = mapped_column(server_default=_now)
    created_at: Mapped[datetime] = mapped_column(server_default=_now)
