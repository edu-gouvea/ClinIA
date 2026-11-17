"""Testes unitários do motor de slots (compute_slots) — sem banco."""

from datetime import UTC, date, datetime, time

from app.services.scheduling.slots import RuleInput, SlotResult, compute_slots

MONDAY = 0
TUESDAY = 1
WEDNESDAY = 2


def rule(weekday: int, start_h: int, start_m: int, end_h: int, end_m: int) -> RuleInput:
    return RuleInput(weekday, time(start_h, start_m), time(end_h, end_m))


def dt_utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def _run(
    rules: list[RuleInput],
    blocks: list[tuple[datetime, datetime]] | None = None,
    occupied: list[tuple[datetime, datetime]] | None = None,
    duration: int = 30,
    timezone: str = "UTC",
    date_from: date | None = None,
    date_to: date | None = None,
    now: datetime | None = None,
    min_notice: int = 0,
    window_days: int = 60,
) -> list[SlotResult]:
    # 2026-01-05 is a Monday
    _from = date_from or date(2026, 1, 5)
    _to = date_to or date(2026, 1, 5)
    _now = now or dt_utc(2026, 1, 5, 0, 0)
    return compute_slots(
        rules=rules,
        blocks=blocks or [],
        occupied=occupied or [],
        duration_minutes=duration,
        timezone=timezone,
        date_from=_from,
        date_to=_to,
        now=_now,
        min_booking_notice_hours=min_notice,
        booking_window_days=window_days,
    )


# 1. Janela de 1h com duração 30min → 2 slots
def test_basic_slot_window():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    slots = _run(rules, duration=30)
    assert len(slots) == 2
    assert slots[0].starts_at == dt_utc(2026, 1, 5, 9, 0)
    assert slots[0].ends_at == dt_utc(2026, 1, 5, 9, 30)
    assert slots[1].starts_at == dt_utc(2026, 1, 5, 9, 30)
    assert slots[1].ends_at == dt_utc(2026, 1, 5, 10, 0)


# 2. Duração não divide a janela exatamente → 1 slot
def test_duration_does_not_divide_evenly():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    slots = _run(rules, duration=40)
    assert len(slots) == 1
    assert slots[0].starts_at == dt_utc(2026, 1, 5, 9, 0)
    assert slots[0].ends_at == dt_utc(2026, 1, 5, 9, 40)


# 3. Slot que começa exatamente no fim da janela → 0 slots
def test_slot_exactly_at_window_end_discarded():
    # Janela de exatamente 30min, duração 30min → 1 slot;
    # mas se window é menor que duração → 0
    rules = [rule(MONDAY, 9, 0, 9, 29)]
    slots = _run(rules, duration=30)
    assert len(slots) == 0


# 4. Bloco cobre toda a janela → 0 slots
def test_block_covers_all_window():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    blocks = [(dt_utc(2026, 1, 5, 9, 0), dt_utc(2026, 1, 5, 10, 0))]
    slots = _run(rules, blocks=blocks, duration=30)
    assert len(slots) == 0


# 5. Bloco cobre só o primeiro slot → só o segundo retorna
def test_block_covers_first_slot():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    blocks = [(dt_utc(2026, 1, 5, 9, 0), dt_utc(2026, 1, 5, 9, 30))]
    slots = _run(rules, blocks=blocks, duration=30)
    assert len(slots) == 1
    assert slots[0].starts_at == dt_utc(2026, 1, 5, 9, 30)


# 6. Bloco all-day (00:00 a 24:00) → 0 slots no dia
def test_block_all_day():
    rules = [rule(MONDAY, 9, 0, 17, 0)]
    blocks = [(dt_utc(2026, 1, 5, 0, 0), dt_utc(2026, 1, 6, 0, 0))]
    slots = _run(rules, blocks=blocks, duration=30)
    assert len(slots) == 0


# 7. Bloco de clínica inteira (holiday) → 0 slots
def test_clinic_holiday_no_slots():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    # Motor não diferencia clinic vs prof block; já foi mesclado na lista passada
    holiday_block = [(dt_utc(2026, 1, 5, 0, 0), dt_utc(2026, 1, 6, 0, 0))]
    slots = _run(rules, blocks=holiday_block, duration=30)
    assert len(slots) == 0


# 8. Agendamento pending bloqueia slot
def test_appointment_pending_blocks_slot():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    occupied = [(dt_utc(2026, 1, 5, 9, 0), dt_utc(2026, 1, 5, 9, 30))]
    slots = _run(rules, occupied=occupied, duration=30)
    assert len(slots) == 1
    assert slots[0].starts_at == dt_utc(2026, 1, 5, 9, 30)


# 9. Agendamento cancelado não entra em occupied → slot livre
def test_appointment_cancelled_not_in_occupied():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    # occupied vazio porque cancelled não é passado pelo service
    slots = _run(rules, occupied=[], duration=30)
    assert len(slots) == 2


# 10. Slots no passado são descartados
def test_past_slot_discarded():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    # now está em 09:35, logo só slot das 09:30 pode ser retornado
    _now = dt_utc(2026, 1, 5, 9, 35)
    slots = _run(rules, duration=30, now=_now)
    assert len(slots) == 0


# 11. Slot dentro da janela de antecedência mínima → descartado
def test_min_booking_notice():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    # now = 08:00, min_notice = 2h → slots antes de 10:00 descartados
    _now = dt_utc(2026, 1, 5, 8, 0)
    slots = _run(rules, duration=30, now=_now, min_notice=2)
    assert len(slots) == 0


# 12. Data além de booking_window_days → 0 slots
def test_beyond_booking_window():
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    # window_days=1 e date_from = now.date() + 1 (já fora)
    _now = dt_utc(2026, 1, 5, 0, 0)
    slots = _run(
        rules,
        duration=30,
        now=_now,
        window_days=1,
        date_from=date(2026, 1, 6),
        date_to=date(2026, 1, 6),
    )
    assert len(slots) == 0


# 13. Sem regras → 0 slots
def test_no_rules_no_slots():
    slots = _run(rules=[], duration=30)
    assert len(slots) == 0


# 14. Fuso horário: janela 09:00–10:00 em America/Sao_Paulo = 12:00–13:00 UTC
def test_timezone_offset():
    # 2026-01-05 é segunda-feira; Sao_Paulo em janeiro = UTC-3
    rules = [rule(MONDAY, 9, 0, 10, 0)]
    _now = dt_utc(2026, 1, 5, 11, 0)  # antes dos slots
    slots = _run(
        rules,
        duration=30,
        timezone="America/Sao_Paulo",
        now=_now,
    )
    assert len(slots) == 2
    assert slots[0].starts_at == dt_utc(2026, 1, 5, 12, 0)
    assert slots[1].starts_at == dt_utc(2026, 1, 5, 12, 30)


# 15. Múltiplos dias consecutivos com regras → 3 × 2 slots
def test_multiple_days():
    # 2026-01-05 Mon, 2026-01-06 Tue, 2026-01-07 Wed
    rules = [
        rule(MONDAY, 9, 0, 10, 0),
        rule(TUESDAY, 9, 0, 10, 0),
        rule(WEDNESDAY, 9, 0, 10, 0),
    ]
    slots = _run(
        rules,
        duration=30,
        date_from=date(2026, 1, 5),
        date_to=date(2026, 1, 7),
    )
    assert len(slots) == 6


# 16. Bloco no meio da janela → slots antes e depois do bloco (09:00, 10:00, 10:30)
def test_partial_block_middle():
    rules = [rule(MONDAY, 9, 0, 11, 0)]
    # Bloco das 09:30 às 10:00 — bloqueia o segundo slot
    # Janela 2h, duração 30min: 4 slots; bloco bloqueia 09:30 → 3 restam
    blocks = [(dt_utc(2026, 1, 5, 9, 30), dt_utc(2026, 1, 5, 10, 0))]
    slots = _run(rules, blocks=blocks, duration=30)
    assert len(slots) == 3
    starts = [s.starts_at for s in slots]
    assert dt_utc(2026, 1, 5, 9, 0) in starts
    assert dt_utc(2026, 1, 5, 10, 0) in starts
    assert dt_utc(2026, 1, 5, 10, 30) in starts
    assert dt_utc(2026, 1, 5, 9, 30) not in starts
