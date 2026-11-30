"""Agenda: consultas, bloqueios, horários e histórico de capacidade. Tudo filtrado por clínica."""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.models import (
    AvailabilitySnapshot,
    CalendarEntry,
    ClinicHour,
    ProfessionalAvailability,
)

if TYPE_CHECKING:
    import uuid


async def get_entry(
    session: AsyncSession, clinic_id: uuid.UUID, entry_id: uuid.UUID, kind: str, *, lock: bool = False
) -> CalendarEntry | None:
    query = select(CalendarEntry).where(
        CalendarEntry.clinic_id == clinic_id, CalendarEntry.id == entry_id, CalendarEntry.kind == kind
    )
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def entries_between(
    session: AsyncSession,
    clinic_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    professional_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    kind: str | None = None,
) -> list[CalendarEntry]:
    """Compromissos não cancelados que tocam ``[start, end)``."""
    query = select(CalendarEntry).where(
        CalendarEntry.clinic_id == clinic_id,
        CalendarEntry.status != "cancelada",
        CalendarEntry.starts_at < end,
        CalendarEntry.ends_at > start,
    )
    if professional_id:
        query = query.where(CalendarEntry.professional_id == professional_id)
    if patient_id:
        query = query.where(CalendarEntry.patient_id == patient_id)
    if kind:
        query = query.where(CalendarEntry.kind == kind)
    return list(await session.scalars(query.order_by(CalendarEntry.starts_at)))


async def all_entries(session: AsyncSession, clinic_id: uuid.UUID, *, since: datetime | None = None):
    query = select(CalendarEntry).where(CalendarEntry.clinic_id == clinic_id)
    if since:
        query = query.where(CalendarEntry.ends_at >= since)
    return list(await session.scalars(query.order_by(CalendarEntry.starts_at, CalendarEntry.id)))


async def patient_appointments(
    session: AsyncSession, clinic_id: uuid.UUID, patient_id: uuid.UUID, *, since: datetime | None = None
) -> list[CalendarEntry]:
    query = select(CalendarEntry).where(
        CalendarEntry.clinic_id == clinic_id,
        CalendarEntry.patient_id == patient_id,
        CalendarEntry.kind == "appointment",
    )
    if since:
        query = query.where(CalendarEntry.starts_at >= since)
    return list(await session.scalars(query.order_by(CalendarEntry.starts_at)))


async def clinic_hours(session: AsyncSession, clinic_id: uuid.UUID) -> list[ClinicHour]:
    query = select(ClinicHour).where(ClinicHour.clinic_id == clinic_id)
    return list(await session.scalars(query.order_by(ClinicHour.weekday, ClinicHour.starts_at)))


async def professional_hours(
    session: AsyncSession, clinic_id: uuid.UUID, professional_id: uuid.UUID | None = None
) -> list[ProfessionalAvailability]:
    query = select(ProfessionalAvailability).where(ProfessionalAvailability.clinic_id == clinic_id)
    if professional_id:
        query = query.where(ProfessionalAvailability.professional_id == professional_id)
    return list(
        await session.scalars(query.order_by(ProfessionalAvailability.weekday, ProfessionalAvailability.starts_at))
    )


async def availability_history(session: AsyncSession, clinic_id: uuid.UUID) -> list[AvailabilitySnapshot]:
    query = select(AvailabilitySnapshot).where(AvailabilitySnapshot.clinic_id == clinic_id)
    return list(await session.scalars(query))


async def last_snapshot_day(session: AsyncSession, clinic_id: uuid.UUID) -> date | None:
    query = select(AvailabilitySnapshot.day).where(AvailabilitySnapshot.clinic_id == clinic_id)
    return await session.scalar(query.order_by(AvailabilitySnapshot.day.desc()).limit(1))


async def add_snapshots(session: AsyncSession, rows: list[dict]) -> None:
    """Idempotente: duas cargas simultâneas do snapshot não colidem."""
    if rows:
        await session.execute(insert(AvailabilitySnapshot).values(rows).on_conflict_do_nothing())


async def appointments_in_range(
    session: AsyncSession, clinic_id: uuid.UUID, start: datetime, end: datetime
) -> list[CalendarEntry]:
    """Consultas de qualquer situação que começam em ``[start, end)``."""
    query = select(CalendarEntry).where(
        CalendarEntry.clinic_id == clinic_id,
        CalendarEntry.kind == "appointment",
        CalendarEntry.starts_at >= start,
        CalendarEntry.starts_at < end,
    )
    return list(await session.scalars(query.order_by(CalendarEntry.starts_at, CalendarEntry.id)))
