"""Consultas e bloqueios. Mesmas regras de ``src/lib/services.ts`` (appointment.*, block.*).

Usado pelas rotas da recepção e pelas ferramentas do agente de IA.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from app.core.errors import ConflictError, InvalidStateError, NotFoundError, ValidationError, field_error
from app.models import CalendarEntry
from app.repositories import calendar as calendar_repo
from app.repositories import catalog as catalog_repo
from app.services.context import ClinicContext, format_time
from app.services.scheduling.availability import Schedule

OPEN = ("agendada", "confirmada")
FINAL_STATUSES = ("confirmada", "cancelada", "realizada", "falta")


@dataclass
class AppointmentInput:
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    specialty: str
    day: date
    start: int  # minutos do dia, hora de parede da clínica
    duration: int
    status: str = "agendada"


@dataclass
class BlockInput:
    professional_id: uuid.UUID
    day: date
    start: int
    end: int
    reason: str


def _stamp(day: date, minute: int) -> str:
    return f"{day.isoformat()} {format_time(minute)}"


async def _specialty_id(ctx: ClinicContext, professional_id: uuid.UUID, name: str) -> uuid.UUID | None:
    """Especialidade atendida pelo profissional (vínculo ativo), pelo nome."""
    specialties = {s.id: s.name for s in await catalog_repo.list_specialties(ctx.session, ctx.clinic_id)}
    for link in await catalog_repo.specialty_links(ctx.session, ctx.clinic_id, professional_id):
        if link.active and specialties.get(link.specialty_id) == name:
            return link.specialty_id
    return None


async def _validate(ctx: ClinicContext, data: AppointmentInput, existing: CalendarEntry | None) -> uuid.UUID:
    if not await catalog_repo.get_patient(ctx.session, ctx.clinic_id, data.patient_id):
        raise ValidationError("Selecione um paciente cadastrado.", "patientId")
    professional = await catalog_repo.get_professional(ctx.session, ctx.clinic_id, data.professional_id)
    if not professional or not professional.active:
        raise ValidationError(
            "Selecione um profissional ativo. Profissionais inativos não recebem novos agendamentos.", "professionalId"
        )
    specialty_id = await _specialty_id(ctx, data.professional_id, data.specialty)
    if not specialty_id:
        raise ValidationError("Selecione uma especialidade atendida pelo profissional.", "specialty")
    if not 15 <= data.duration <= 240:
        raise ValidationError("A duração deve ser um número inteiro entre 15 e 240 minutos.", "duration")
    if data.status not in OPEN:
        raise ValidationError("Uma consulta nova ou remarcada deve estar agendada ou confirmada.", "status")
    starts_at = ctx.to_utc(data.day, data.start)
    ends_at = ctx.to_utc(data.day, data.start + data.duration)
    if starts_at <= ctx.now:
        raise ValidationError("Escolha um horário futuro.", "start")

    schedule = await Schedule.load(ctx, data.day, data.day)
    if not schedule.covers(data.professional_id, data.day, data.start, data.start + data.duration):
        raise field_error(
            ConflictError,
            "O intervalo completo está fora da disponibilidade ou contém um bloqueio. Escolha outro horário.",
            "start",
        )
    exclude = existing.id if existing else None
    overlapping = await calendar_repo.entries_between(
        ctx.session, ctx.clinic_id, starts_at, ends_at, kind="appointment"
    )
    if any(e.professional_id == data.professional_id and e.id != exclude for e in overlapping):
        raise field_error(
            ConflictError, "O profissional já tem uma consulta neste intervalo. Escolha outro horário.", "start"
        )
    if any(e.patient_id == data.patient_id and e.id != exclude for e in overlapping):
        raise field_error(
            ConflictError, "O paciente já tem uma consulta neste intervalo. Escolha outro horário.", "start"
        )
    return specialty_id


async def get_appointment(ctx: ClinicContext, appointment_id: uuid.UUID, *, lock: bool = False) -> CalendarEntry:
    entry = await calendar_repo.get_entry(ctx.session, ctx.clinic_id, appointment_id, "appointment", lock=lock)
    if not entry:
        raise NotFoundError("Consulta não encontrada. Reabra a agenda e tente novamente.")
    return entry


async def create_appointment(ctx: ClinicContext, data: AppointmentInput, *, source: str = "recepção") -> CalendarEntry:
    specialty_id = await _validate(ctx, data, None)
    entry = CalendarEntry(
        clinic_id=ctx.clinic_id,
        id=uuid.uuid4(),
        created_at=ctx.now,
        professional_id=data.professional_id,
        patient_id=data.patient_id,
        specialty_id=specialty_id,
        kind="appointment",
        starts_at=ctx.to_utc(data.day, data.start),
        ends_at=ctx.to_utc(data.day, data.start + data.duration),
        status=data.status,
        created_by=ctx.actor_id,
    )
    ctx.session.add(entry)
    ctx.audit("appointment.create", "appointment", entry.id, f"Consulta cadastrada pela {source}.")
    await ctx.session.flush()
    return entry


async def reschedule_appointment(
    ctx: ClinicContext, appointment_id: uuid.UUID, data: AppointmentInput
) -> CalendarEntry:
    entry = await get_appointment(ctx, appointment_id, lock=True)
    if entry.status not in OPEN:
        raise InvalidStateError("Consultas concluídas ou canceladas preservam o histórico e não podem ser remarcadas.")
    if data.patient_id != entry.patient_id:
        raise ValidationError("O paciente não pode ser alterado em uma remarcação.", "patientId")
    specialties = {s.id: s.name for s in await catalog_repo.list_specialties(ctx.session, ctx.clinic_id)}
    if data.specialty != specialties.get(entry.specialty_id):
        raise ValidationError("A remarcação deve manter a especialidade da consulta.", "specialty")
    if not await _specialty_id(ctx, data.professional_id, data.specialty):
        raise ValidationError("Escolha um profissional da mesma especialidade da consulta.", "professionalId")
    specialty_id = await _validate(ctx, data, entry)

    local_start = ctx.local(entry.starts_at)
    previous = _stamp(local_start.date(), local_start.hour * 60 + local_start.minute)
    new = _stamp(data.day, data.start)
    entry.professional_id = data.professional_id
    entry.specialty_id = specialty_id
    entry.starts_at = ctx.to_utc(data.day, data.start)
    entry.ends_at = ctx.to_utc(data.day, data.start + data.duration)
    entry.status = data.status
    ctx.audit(
        "appointment.reschedule",
        "appointment",
        entry.id,
        f"Consulta alterada de {previous} para {new} ({data.duration} min).",
        previousStart=previous,
        newStart=new,
    )
    await ctx.session.flush()
    return entry


async def set_status(ctx: ClinicContext, appointment_id: uuid.UUID, status: str, reason: str | None = None):
    entry = await get_appointment(ctx, appointment_id, lock=True)
    if entry.status not in OPEN:
        raise InvalidStateError("Esta consulta já tem um resultado final. O histórico foi preservado.")
    if status not in FINAL_STATUSES:
        raise InvalidStateError("Essa alteração de situação não é permitida.")
    if entry.status == status:
        raise InvalidStateError("A consulta já está nesta situação.")
    if status in ("realizada", "falta") and ctx.local(entry.starts_at).date() > ctx.today:
        raise InvalidStateError(
            "Realização e falta só podem ser registradas em consultas de hoje ou de dias anteriores, "
            "nunca de dias futuros."
        )
    entry.status = status
    description = f"Situação alterada para {status}."
    if status == "cancelada":
        entry.reason = (reason or "").strip() or "Motivo não informado."
        description += f" Motivo: {entry.reason}"
    ctx.audit(f"appointment.{status}", "appointment", entry.id, description)
    await ctx.session.flush()
    return entry


# ── bloqueios ────────────────────────────────────────────────────────────────


async def save_block(ctx: ClinicContext, data: BlockInput, block_id: uuid.UUID | None = None) -> CalendarEntry:
    existing = None
    if block_id:
        existing = await calendar_repo.get_entry(ctx.session, ctx.clinic_id, block_id, "block", lock=True)
        if not existing or existing.status != "bloqueado":
            raise NotFoundError("Bloqueio não encontrado.")
    if not await catalog_repo.get_professional(ctx.session, ctx.clinic_id, data.professional_id):
        raise ValidationError("Selecione um profissional.", "professionalId")
    if data.start >= data.end:
        raise ValidationError("Informe data e intervalo válidos para o bloqueio.", "start")
    starts_at, ends_at = ctx.to_utc(data.day, data.start), ctx.to_utc(data.day, data.end)
    if starts_at <= ctx.now:
        raise ValidationError("Crie bloqueios somente em horários futuros.", "start")
    reason = data.reason.strip()
    if not reason:
        raise ValidationError("Informe o motivo do bloqueio.", "reason")
    busy = await calendar_repo.entries_between(
        ctx.session, ctx.clinic_id, starts_at, ends_at, professional_id=data.professional_id
    )
    busy = [entry for entry in busy if entry.id != block_id]
    if any(entry.kind == "appointment" for entry in busy):
        raise field_error(
            ConflictError, "Existem consultas nesse intervalo. Remarque ou cancele antes de criar o bloqueio.", "start"
        )
    if busy:
        raise field_error(ConflictError, "Já existe um bloqueio nesse intervalo.", "start")

    if existing:
        existing.professional_id, existing.starts_at, existing.ends_at = data.professional_id, starts_at, ends_at
        existing.reason = reason
        block = existing
    else:
        block = CalendarEntry(
            clinic_id=ctx.clinic_id,
            id=uuid.uuid4(),
            created_at=ctx.now,
            professional_id=data.professional_id,
            kind="block",
            starts_at=starts_at,
            ends_at=ends_at,
            status="bloqueado",
            reason=reason,
            created_by=ctx.actor_id,
        )
        ctx.session.add(block)
    ctx.audit("block.save", "block", block.id, f"Bloqueio em {_stamp(data.day, data.start)}: {reason}.")
    await ctx.session.flush()
    return block


async def delete_block(ctx: ClinicContext, block_id: uuid.UUID) -> None:
    """O histórico é preservado: o bloqueio é cancelado e deixa de ocupar a agenda."""
    block = await calendar_repo.get_entry(ctx.session, ctx.clinic_id, block_id, "block", lock=True)
    if not block or block.status != "bloqueado":
        raise NotFoundError("Bloqueio não encontrado.")
    block.status = "cancelada"
    ctx.audit("block.delete", "block", block.id, "Bloqueio removido.")
    await ctx.session.flush()


async def upcoming_for_patient(ctx: ClinicContext, patient_id: uuid.UUID) -> list[CalendarEntry]:
    """Consultas em aberto do paciente, de agora em diante (ferramenta da IA)."""
    since = ctx.now - timedelta(hours=1)
    rows = await calendar_repo.patient_appointments(ctx.session, ctx.clinic_id, patient_id, since=since)
    return [row for row in rows if row.status in OPEN]
