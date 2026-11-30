"""Disponibilidade efetiva: horário da clínica ∩ horário do profissional − bloqueios.

Mesmas regras de ``src/lib/metrics.ts`` (getAvailability/getFreeSlots) e ``booking.ts``.
Os intervalos são minutos do dia, na hora de parede da clínica.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

from app.repositories import calendar as calendar_repo
from app.repositories import catalog as catalog_repo
from app.services.context import ClinicContext, format_time, js_weekday, minute_of

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable

    from app.models import CalendarEntry, Professional

Interval = tuple[int, int]
SLOT_STEP = 30


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    result: list[Interval] = []
    for start, end in sorted(intervals):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def subtract(intervals: list[Interval], busy: Iterable[Interval]) -> list[Interval]:
    for busy_start, busy_end in busy:
        remaining: list[Interval] = []
        for start, end in intervals:
            if busy_end <= start or busy_start >= end:
                remaining.append((start, end))
                continue
            if busy_start > start:
                remaining.append((start, busy_start))
            if busy_end < end:
                remaining.append((busy_end, end))
        intervals = remaining
    return intervals


def day_span(ctx: ClinicContext, entry: CalendarEntry, day: date) -> Interval:
    """Trecho do compromisso que cai em ``day``, em minutos do dia."""
    day_start = ctx.to_utc(day, 0)
    start = max(0, int((entry.starts_at - day_start).total_seconds() // 60))
    end = min(24 * 60, int((entry.ends_at - day_start).total_seconds() // 60))
    return start, end


class Schedule:
    """Horários semanais e compromissos de um intervalo de dias, carregados uma vez."""

    def __init__(self, ctx: ClinicContext, clinic, professional, entries: list[CalendarEntry], active: set[uuid.UUID]):
        self.ctx = ctx
        self._clinic = clinic  # weekday -> [Interval]
        self._professional = professional  # (professional_id, weekday) -> [Interval]
        self._entries = entries
        self.active = active

    @classmethod
    async def load(cls, ctx: ClinicContext, first: date, last: date) -> Schedule:
        clinic: dict[int, list[Interval]] = {}
        for row in await calendar_repo.clinic_hours(ctx.session, ctx.clinic_id):
            clinic.setdefault(row.weekday, []).append((minute_of(row.starts_at), minute_of(row.ends_at)))
        professional: dict[tuple[uuid.UUID, int], list[Interval]] = {}
        for row in await calendar_repo.professional_hours(ctx.session, ctx.clinic_id):
            key = (row.professional_id, row.weekday)
            professional.setdefault(key, []).append((minute_of(row.starts_at), minute_of(row.ends_at)))
        entries = await calendar_repo.entries_between(
            ctx.session, ctx.clinic_id, ctx.to_utc(first, 0), ctx.to_utc(last + timedelta(days=1), 0)
        )
        people: list[Professional] = await catalog_repo.list_professionals(ctx.session, ctx.clinic_id)
        return cls(ctx, clinic, professional, entries, {p.id for p in people if p.active})

    def _busy(self, professional_id: uuid.UUID, day: date, kind: str, exclude: uuid.UUID | None = None):
        return [
            day_span(self.ctx, entry, day)
            for entry in self._entries
            if entry.professional_id == professional_id
            and entry.kind == kind
            and entry.id != exclude
            and self.ctx.local(entry.starts_at).date() <= day <= self.ctx.local(entry.ends_at).date()
        ]

    def availability(self, professional_id: uuid.UUID, day: date) -> list[Interval]:
        if professional_id not in self.active:
            return []
        weekday = js_weekday(day)
        windows = [
            (max(start, c_start), min(end, c_end))
            for start, end in self._professional.get((professional_id, weekday), [])
            for c_start, c_end in self._clinic.get(weekday, [])
            if max(start, c_start) < min(end, c_end)
        ]
        blocks = [span for span in self._busy(professional_id, day, "block") if span[0] < span[1]]
        return subtract(merge(windows), blocks)

    def covers(self, professional_id: uuid.UUID, day: date, start: int, end: int) -> bool:
        return any(a <= start and end <= b for a, b in self.availability(professional_id, day))

    def free_slots(
        self,
        professional_id: uuid.UUID,
        day: date,
        duration: int,
        *,
        patient_id: uuid.UUID | None = None,
        exclude: uuid.UUID | None = None,
    ) -> list[str]:
        """Inícios livres em grade de 30 min, só no futuro, sem conflito do profissional nem do paciente."""
        if duration <= 0:
            return []
        busy = self._busy(professional_id, day, "appointment", exclude)
        if patient_id:
            busy += [
                day_span(self.ctx, entry, day)
                for entry in self._entries
                if entry.patient_id == patient_id
                and entry.id != exclude
                and self.ctx.local(entry.starts_at).date() == day
            ]
        slots: list[str] = []
        for window_start, window_end in self.availability(professional_id, day):
            for start in range(window_start, window_end - duration + 1, SLOT_STEP):
                if self.ctx.to_utc(day, start) <= self.ctx.now:
                    continue
                if any(start < b_end and start + duration > b_start for b_start, b_end in busy):
                    continue
                slots.append(format_time(start))
        return slots


async def free_slots(
    ctx: ClinicContext,
    professional_id: uuid.UUID,
    day: date,
    duration: int = 30,
    *,
    patient_id: uuid.UUID | None = None,
    exclude: uuid.UUID | None = None,
) -> list[str]:
    schedule = await Schedule.load(ctx, day, day)
    return schedule.free_slots(professional_id, day, duration, patient_id=patient_id, exclude=exclude)


async def record_history(ctx: ClinicContext, days: int = 30) -> None:
    """Grava a disponibilidade dos dias já encerrados que ainda não têm registro.

    Roda na carga do snapshot: congela a capacidade de ontem para trás com a escala vigente,
    para que mudanças futuras de horário não alterem indicadores de períodos passados.
    """
    yesterday = ctx.today - timedelta(days=1)
    last = await calendar_repo.last_snapshot_day(ctx.session, ctx.clinic_id)
    first = max(
        (last + timedelta(days=1)) if last else yesterday - timedelta(days=days), yesterday - timedelta(days=days)
    )
    if first > yesterday:
        return
    schedule = await Schedule.load(ctx, first, yesterday)
    rows = []
    day = first
    while day <= yesterday:
        for professional_id in schedule.active:
            intervals = schedule.availability(professional_id, day)
            rows.append(
                {
                    "clinic_id": ctx.clinic_id,
                    "professional_id": professional_id,
                    "day": day,
                    "intervals": [{"start": format_time(a), "end": format_time(b)} for a, b in intervals],
                }
            )
        day += timedelta(days=1)
    await calendar_repo.add_snapshots(ctx.session, rows)
