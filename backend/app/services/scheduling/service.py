"""Serviço de agendamento: slots e disponibilidade."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from app.repositories.appointment import appointment_repo
from app.repositories.availability import availability_block_repo, availability_rule_repo
from app.repositories.professional import professional_repo
from app.services.scheduling.slots import RuleInput, SlotResult, compute_slots

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


async def get_slots_for_professional(
    session: AsyncSession,
    clinic_id: UUID,
    professional_id: UUID,
    date_from: date,
    date_to: date,
    timezone: str,
    min_booking_notice_hours: int = 2,
    booking_window_days: int = 30,
) -> list[SlotResult]:
    """Retorna slots livres para um profissional no intervalo de datas."""
    professional = await professional_repo.get(session, professional_id, clinic_id)
    if professional is None:
        return []

    rules_raw = await availability_rule_repo.list_for_professional(
        session, professional_id, clinic_id
    )
    rules = [
        RuleInput(weekday=r.weekday, start_time=r.start_time, end_time=r.end_time)
        for r in rules_raw
    ]

    blocks_raw = await availability_block_repo.list_for_professional(
        session, professional_id, clinic_id
    )
    blocks = [(b.starts_at, b.ends_at) for b in blocks_raw]

    appts = await appointment_repo.list_for_professional(
        session, professional_id, clinic_id,
        date_from=datetime.combine(date_from, datetime.min.time()),
        date_to=datetime.combine(date_to, datetime.max.time()),
    )
    existing = [(a.starts_at, a.ends_at) for a in appts]

    return compute_slots(
        rules=rules,
        blocks=blocks,
        existing_appointments=existing,
        professional_id=professional_id,
        duration_minutes=professional.appointment_duration_minutes,
        date_from=date_from,
        date_to=date_to,
        timezone=timezone,
        min_booking_notice_hours=min_booking_notice_hours,
    )


async def is_slot_available(
    session: AsyncSession,
    clinic_id: UUID,
    professional_id: UUID,
    starts_at: datetime,
    timezone: str,
    min_booking_notice_hours: int = 2,
) -> bool:
    """Verifica se um slot específico está disponível."""
    slots = await get_slots_for_professional(
        session=session,
        clinic_id=clinic_id,
        professional_id=professional_id,
        date_from=starts_at.date(),
        date_to=starts_at.date(),
        timezone=timezone,
        min_booking_notice_hours=min_booking_notice_hours,
    )
    return any(s.starts_at == starts_at for s in slots)
