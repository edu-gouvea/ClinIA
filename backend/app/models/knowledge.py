"""Modelo KnowledgeDocument."""

from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, Computed, String, Text, text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class KnowledgeCategory(StrEnum):
    FAQ = "faq"
    POLICY = "policy"
    PREPARATION = "preparation"
    PRICING = "pricing"
    GENERAL = "general"


class KnowledgeDocument(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "knowledge_documents"

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('pt_unaccent', coalesce(title, '') || ' ' || coalesce(content, ''))",
            persisted=True,
        ),
        nullable=True,
        deferred=True,
    )
