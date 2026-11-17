"""Modelos Conversation, Message e HumanHandoff."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import UUID, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class ConversationChannel(StrEnum):
    SIMULATOR = "simulator"
    WHATSAPP = "whatsapp"


class ConversationStatus(StrEnum):
    BOT = "bot"
    WAITING_HUMAN = "waiting_human"
    HUMAN = "human"
    CLOSED = "closed"


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageSenderType(StrEnum):
    PATIENT = "patient"
    AGENT = "agent"
    ATTENDANT = "attendant"
    SYSTEM = "system"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class HandoffRequestedBy(StrEnum):
    AGENT = "agent"
    PATIENT = "patient"
    ATTENDANT = "attendant"
    SYSTEM = "system"


class Conversation(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        # Índice único parcial: só uma conversa aberta por telefone+canal+clínica
        # Criado manualmente na migração (WHERE status <> 'closed')
        Index(
            "uq_conversations_open",
            "clinic_id",
            "channel",
            "contact_phone",
            unique=True,
            postgresql_where=text("status <> 'closed'"),
        ),
    )

    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(30), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("patients.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_message_at: Mapped[datetime | None] = mapped_column(nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)


class Message(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index(
            "uq_messages_external_id",
            "clinic_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    sender_type: Mapped[str] = mapped_column(String(20), nullable=False)
    sender_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default=text("'pending'")
    )
    metadata_: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )


class HumanHandoff(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "human_handoffs"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(nullable=False)
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    returned_to_bot_at: Mapped[datetime | None] = mapped_column(nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(nullable=True)
