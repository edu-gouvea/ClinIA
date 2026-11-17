"""Motor de horários livres — função pura, sem banco."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass
class RuleInput:
    weekday: int  # 0=Segunda … 6=Domingo
    start_time: time  # hora local
    end_time: time  # hora local


@dataclass
class SlotResult:
    starts_at: datetime  # UTC aware
    ends_at: datetime  # UTC aware


def compute_slots(
    rules: list[RuleInput],
    blocks: list[tuple[datetime, datetime]],
    occupied: list[tuple[datetime, datetime]],
    duration_minutes: int,
    timezone: str,
    date_from: date,
    date_to: date,
    now: datetime,
    min_booking_notice_hours: int,
    booking_window_days: int,
) -> list[SlotResult]:
    """Devolve todos os horários livres no período.

    Regras de descarte:
    - slot_start < now + min_booking_notice_hours
    - slot_start.date() >= now.date() + booking_window_days
    - sobreposição com qualquer bloco ou intervalo ocupado
    - slot não cabe inteiro antes do fim da janela (slot_end > window_end)
    """
    tz = ZoneInfo(timezone)
    min_start = now + timedelta(hours=min_booking_notice_hours)
    max_start_date = now.date() + timedelta(days=booking_window_days)
    duration = timedelta(minutes=duration_minutes)
    all_intervals = blocks + occupied

    result: list[SlotResult] = []

    current = date_from
    while current <= date_to:
        if current >= max_start_date:
            break
        weekday = current.weekday()  # 0=Monday como CRM
        day_rules = [r for r in rules if r.weekday == weekday]

        for rule in day_rules:
            window_start = datetime(
                current.year,
                current.month,
                current.day,
                rule.start_time.hour,
                rule.start_time.minute,
                tzinfo=tz,
            )
            window_end = datetime(
                current.year,
                current.month,
                current.day,
                rule.end_time.hour,
                rule.end_time.minute,
                tzinfo=tz,
            )
            ws_utc = window_start.astimezone(UTC)
            we_utc = window_end.astimezone(UTC)

            slot_start = ws_utc
            while True:
                slot_end = slot_start + duration
                if slot_end > we_utc:  # não cabe antes do fim da janela
                    break
                if slot_start < min_start:
                    slot_start += duration
                    continue
                overlaps = any(
                    slot_start < b_end and slot_end > b_start
                    for b_start, b_end in all_intervals
                )
                if not overlaps:
                    result.append(SlotResult(starts_at=slot_start, ends_at=slot_end))
                slot_start += duration

        current += timedelta(days=1)

    return result
