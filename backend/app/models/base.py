"""Mixins compartilhados por todos os modelos SQLAlchemy."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import UUID, ForeignKey, text
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UUIDMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow,
        server_default=text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow,
        server_default=text("now()"),
        onupdate=_utcnow,
    )


class CreatedAtMixin:
    """Versão sem updated_at — para tabelas imutáveis como audit_logs."""

    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow,
        server_default=text("now()"),
    )


class ClinicMixin:
    @declared_attr
    def clinic_id(cls) -> Mapped[uuid.UUID]:  # noqa: N805
        return mapped_column(
            UUID(as_uuid=True),
            ForeignKey("clinics.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
