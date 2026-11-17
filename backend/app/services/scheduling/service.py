"""Busca dados do banco e executa o motor de slots."""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import AppointmentStatus
from app.repositories.appointment import appointment_repo
from app.repositories.availability import availability_block_repo, availability_rule_repo
from app.services.scheduling.slots import RuleInput, SlotResult, compute_slots


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


async def get_slots_for_professional(
    session: AsyncSession,
    clinic_id: UUID,
    professional_id: UUID,
    duration_minutes: int,
    timezone: str,
    date_from: date,
    date_to: date,
    min_booking_notice_hours: int,
    booking_window_days: int,
    now: datetime | None = None,
) -> list[SlotResult]:
    if now is None:
        now = datetime.now(UTC)

    rules_orm = await availability_rule_repo.list_for_professional(
        session, professional_id, clinic_id
    )
    rules = [RuleInput(r.weekday, r.start_time, r.end_time) for r in rules_orm]

    period_start = datetime(date_from.year, date_from.month, date_from.day, tzinfo=UTC)
    period_end = datetime(date_to.year, date_to.month, date_to.day, 23, 59, 59, tzinfo=UTC)

    blocks_orm = await availability_block_repo.list_for_clinic_period(
        session,
        clinic_id,
        professional_id=professional_id,
        date_from_dt=period_start,
        date_to_dt=period_end,
    )
    blocks = [
        (_ensure_utc(b.starts_at), _ensure_utc(b.ends_at)) for b in blocks_orm
    ]

    appts = await appointment_repo.list_for_professional(
        session,
        professional_id,
        clinic_id,
        date_from=period_start,
        date_to=period_end,
    )
    occupied = []
    for a in appts:
        if a.status in (AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED):
            occupied.append((_ensure_utc(a.starts_at), _ensure_utc(a.ends_at)))

    return compute_slots(
        rules=rules,
        blocks=blocks,
        occupied=occupied,
        duration_minutes=duration_minutes,
        timezone=timezone,
        date_from=date_from,
        date_to=date_to,
        now=now,
        min_booking_notice_hours=min_booking_notice_hours,
        booking_window_days=booking_window_days,
    )


async def is_slot_available(
    session: AsyncSession,
    clinic_id: UUID,
    professional_id: UUID,
    starts_at: datetime,
    duration_minutes: int,
    timezone: str,
    min_booking_notice_hours: int,
    booking_window_days: int,
) -> bool:
    """Verifica se um horário específico está livre. Usado na Fase 6."""
    target_date = starts_at.date()
    slots = await get_slots_for_professional(
        session,
        clinic_id,
        professional_id,
        duration_minutes,
        timezone,
        target_date,
        target_date,
        min_booking_notice_hours,
        booking_window_days,
    )
    return any(s.starts_at == starts_at for s in slots)
