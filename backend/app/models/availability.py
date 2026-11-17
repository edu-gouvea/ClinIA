"""Modelos AvailabilityRule e AvailabilityBlock."""

import uuid
from datetime import datetime, time

from sqlalchemy import UUID, CheckConstraint, ForeignKey, SmallInteger, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ClinicMixin, TimestampMixin, UUIDMixin


class AvailabilityRule(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "availability_rules"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_availability_rules_end_after_start"),
        CheckConstraint(
            "weekday >= 0 AND weekday <= 6",
            name="ck_availability_rules_weekday_range",
        ),
    )

    professional_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("professionals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)


class AvailabilityBlock(UUIDMixin, TimestampMixin, ClinicMixin, Base):
    __tablename__ = "availability_blocks"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_availability_blocks_ends_after_starts"),
    )

    professional_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("professionals.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    reason: Mapped[str | None] = mapped_column(nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
