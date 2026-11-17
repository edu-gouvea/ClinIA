"""Motor de cálculo de slots de disponibilidade (função pura)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo


@dataclass
class RuleInput:
    weekday: int
    start_time: time
    end_time: time


@dataclass
class SlotResult:
    starts_at: datetime
    ends_at: datetime
    professional_id: Any
    duration_minutes: int


def compute_slots(
    rules: list[RuleInput],
    blocks: list[tuple[datetime, datetime]],
    existing_appointments: list[tuple[datetime, datetime]],
    professional_id: Any,
    duration_minutes: int,
    date_from: date,
    date_to: date,
    timezone: str,
    min_booking_notice_hours: int = 2,
) -> list[SlotResult]:
    """
    Calcula slots disponíveis para um profissional num intervalo de datas.
    Retorna lista de SlotResult ordenados por starts_at.
    """
    tz = ZoneInfo(timezone)
    now = datetime.now(tz)
    cutoff = now + timedelta(hours=min_booking_notice_hours)

    # Converter blocks e appointments para UTC naive para comparação
    busy_intervals: list[tuple[datetime, datetime]] = []
    for s, e in blocks:
        s_aware = s if s.tzinfo else s.replace(tzinfo=tz)
        e_aware = e if e.tzinfo else e.replace(tzinfo=tz)
        busy_intervals.append((s_aware, e_aware))
    for s, e in existing_appointments:
        s_aware = s if s.tzinfo else s.replace(tzinfo=tz)
        e_aware = e if e.tzinfo else e.replace(tzinfo=tz)
        busy_intervals.append((s_aware, e_aware))

    slots: list[SlotResult] = []
    current_date = date_from
    while current_date <= date_to:
        weekday = current_date.weekday()
        for rule in rules:
            if rule.weekday != weekday:
                continue

            # Iterar sobre slots neste dia
            slot_start = datetime.combine(current_date, rule.start_time, tzinfo=tz)
            slot_end_rule = datetime.combine(current_date, rule.end_time, tzinfo=tz)

            while True:
                slot_end = slot_start + timedelta(minutes=duration_minutes)
                if slot_end > slot_end_rule:
                    break
                # Verificar antecedência mínima
                if slot_start < cutoff:
                    slot_start = slot_end
                    continue
                # Verificar conflito com busy_intervals
                is_busy = any(
                    b_start < slot_end and slot_start < b_end
                    for b_start, b_end in busy_intervals
                )
                if not is_busy:
                    slots.append(
                        SlotResult(
                            starts_at=slot_start,
                            ends_at=slot_end,
                            professional_id=professional_id,
                            duration_minutes=duration_minutes,
                        )
                    )
                slot_start = slot_end

        current_date += timedelta(days=1)

    return slots
