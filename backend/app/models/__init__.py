"""Modelos SQLAlchemy do esquema ``clinia``.

O DDL é mantido pelas revisões SQL do Alembic (``alembic/versions/sql``): exclusões GiST,
RLS, views e triggers não cabem no metadata. Os modelos só mapeiam as colunas.
"""

from app.models.tables import (
    AiRun,
    AssistantEntry,
    AuditEvent,
    AvailabilitySnapshot,
    CalendarEntry,
    ChannelMessage,
    Clinic,
    ClinicHour,
    Conversation,
    ConversationSession,
    HumanHandoff,
    Insurance,
    KnowledgeDocument,
    Message,
    Patient,
    Professional,
    ProfessionalAvailability,
    ProfessionalSpecialty,
    Specialty,
    User,
)

__all__ = [
    "AiRun",
    "AssistantEntry",
    "AuditEvent",
    "AvailabilitySnapshot",
    "CalendarEntry",
    "ChannelMessage",
    "Clinic",
    "ClinicHour",
    "Conversation",
    "ConversationSession",
    "HumanHandoff",
    "Insurance",
    "KnowledgeDocument",
    "Message",
    "Patient",
    "Professional",
    "ProfessionalAvailability",
    "ProfessionalSpecialty",
    "Specialty",
    "User",
]
