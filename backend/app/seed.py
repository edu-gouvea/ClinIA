"""Seed de demonstração: a Clínica Florescer do CRM (``src/lib/demo-data.ts``), no banco.

Dados fictícios. Datas relativas ao dia de referência: 65 dias de histórico e 12 futuros.
Uso: ``make seed`` (ou ``python scripts/seed.py``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from app.core.security import hash_password
from app.models import (
    AuditEvent,
    CalendarEntry,
    Clinic,
    ClinicHour,
    Conversation,
    ConversationSession,
    HumanHandoff,
    Insurance,
    KnowledgeDocument,
    Message,
    Patient,
    Professional,
    ProfessionalAvailability,
    ProfessionalSpecialty,
    Specialty,
    User,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

CLINIC_SLUG = "florescer"
TIMEZONE = "America/Recife"
DEFAULT_PASSWORD = "clinia-demo"
_NAMESPACE = uuid.UUID("6f1d2c1e-7a54-4c0b-9a55-c11a1a000001")

USERS = [
    ("user-marina", "Marina Costa", "marina@florescer.example", "admin", "Administradora"),
    ("user-rafael", "Rafael Melo", "rafael@florescer.example", "attendant", "Atendente"),
    ("user-beatriz", "Beatriz Lima", "beatriz@florescer.example", "attendant", "Atendente"),
]
INSURANCES = ["Particular", "Viva Saúde", "Bem-estar Saúde", "UniCuidado"]
SPECIALTIES = ["Cardiologia", "Dermatologia", "Fisioterapia", "Nutrição"]
# weekday: 0 = domingo ... 6 = sábado (mesma convenção do CRM)
CLINIC_HOURS = [(d, "08:00", "18:00") for d in (1, 2, 3, 4, 5)] + [(6, "08:00", "14:00"), (0, "08:00", "12:00")]
PATIENTS = [
    ("Ana Beatriz Santos", "Viva Saúde"), ("Pedro Almeida", "Particular"),
    ("Juliana Ferreira", "Bem-estar Saúde"), ("Carlos Eduardo Lima", "UniCuidado"),
    ("Mariana Oliveira", "Viva Saúde"), ("Fernanda Rocha", "Particular"),
    ("Gabriel Souza", "UniCuidado"), ("Camila Nunes", "Bem-estar Saúde"),
    ("Rafael Martins", "Particular"), ("Larissa Costa", "Viva Saúde"),
    ("Bruno Teixeira", "UniCuidado"), ("Isabela Duarte", "Viva Saúde"),
    ("Lucas Barros", "Particular"), ("Sofia Andrade", "Bem-estar Saúde"),
    ("Mateus Ribeiro", "UniCuidado"), ("Helena Carvalho", "Particular"),
    ("Renata Alves", "Viva Saúde"), ("Diego Moreira", "Particular"),
    ("Patrícia Melo", "Bem-estar Saúde"), ("Tiago Araújo", "UniCuidado"),
    ("Luiza Farias", "Particular"), ("André Monteiro", "Viva Saúde"),
    ("Daniela Pires", "UniCuidado"), ("Vinícius Freitas", "Particular"),
]  # fmt: skip


def _slots(days: tuple[int, ...], start: str, end: str) -> list[tuple[int, str, str]]:
    return [(d, start, end) for d in days]


PROFESSIONALS = [
    ("pro-clara", "Dra. Clara Mendes", "Cardiologia", "#266b53",
     _slots((0, 1, 2, 3, 4, 5, 6), "08:00", "12:00") + _slots((1, 2, 3, 4, 5), "13:00", "17:00")),
    ("pro-lucas", "Dr. Lucas Vieira", "Dermatologia", "#6f75a8",
     _slots((1, 2, 3, 4, 5, 6), "09:00", "12:00") + _slots((1, 2, 4, 5), "13:00", "18:00")),
    ("pro-bianca", "Bianca Torres", "Fisioterapia", "#b7874a",
     _slots((1, 2, 3, 4, 5), "08:00", "12:00") + _slots((1, 2, 3, 4, 5), "14:00", "18:00")),
    ("pro-helena", "Helena Duarte", "Nutrição", "#a56b82",
     _slots((1, 3, 5, 6), "08:00", "12:00") + _slots((2, 4), "13:00", "17:00")),
]  # fmt: skip
BLOCKS = [
    ("pro-clara", 1, "14:00", "15:00", "Reunião de equipe"),
    ("pro-lucas", 2, "10:00", "11:00", "Indisponibilidade informada"),
    ("pro-bianca", -3, "14:00", "15:00", "Reunião administrativa"),
]
KNOWLEDGE = [
    ("Horários e canais de atendimento", "Horários",
     "A recepção atende de segunda a sexta das 08:00 às 18:00, aos sábados das 08:00 às 14:00 e aos domingos "
     "das 08:00 às 12:00. Dúvidas administrativas e agendamentos podem ser feitos pelo WhatsApp."),
    ("Convênios disponíveis", "Convênios",
     "A clínica trabalha com Viva Saúde, Bem-estar Saúde, UniCuidado e atendimento particular. A elegibilidade "
     "de cada cadastro é confirmada pela recepção antes da consulta."),
    ("Documentos para a primeira visita", "Preparos administrativos",
     "Para o cadastro administrativo, informe nome completo, telefone e convênio. Leve um documento com foto e "
     "a carteirinha do convênio. Não envie informações clínicas por este canal."),
    ("Política de remarcação", "Políticas",
     "Remarcações e cancelamentos podem ser pedidos pelo WhatsApp. O novo horário depende da disponibilidade "
     "da agenda. Pedimos aviso com pelo menos 24 horas de antecedência."),
]  # fmt: skip
SCENARIOS = [
    (1, "aguardando", None, "Pedido de remarcação", "Bom dia! Preciso remarcar minha consulta de hoje."),
    (2, "ia", None, None, "Vocês atendem pelo convênio Viva Saúde?"),
    (3, "humano", "user-marina", "Confirmação de horário", "Perfeito, confirmo minha presença. Obrigada!"),
    (4, "humano", "user-rafael", "Dúvida administrativa", "Qual é o endereço da clínica?"),
    (5, "aguardando", None, "Solicitação de atendimento humano", "Gostaria de falar com uma pessoa da recepção."),
    (6, "encerrada", None, "Agendamento concluído", "Combinado. Até lá!"),
    (7, "ia", None, None, "Quais são os horários de atendimento?"),
    (8, "encerrada", None, "Informação administrativa enviada", "Obrigada pela atenção."),
]


def stable_id(key: str) -> uuid.UUID:
    """IDs determinísticos: o mesmo seed gera os mesmos registros."""
    return uuid.uuid5(_NAMESPACE, key)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _time(hhmm: str) -> time:
    return time(int(hhmm[:2]), int(hhmm[3:]))


def _js_weekday(day: date) -> int:
    return (day.weekday() + 1) % 7


async def seed_demo(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    password: str = DEFAULT_PASSWORD,
) -> uuid.UUID | None:
    """Cria a clínica de demonstração na transação atual. Devolve ``None`` se já existir."""
    if await session.scalar(select(Clinic.id).where(Clinic.slug == CLINIC_SLUG)):
        return None

    tz = ZoneInfo(TIMEZONE)
    now = (now or datetime.now(UTC)).astimezone(tz)
    today = now.date()

    def at(day: date, minute: int) -> datetime:
        local = datetime.combine(day, time(0), tz) + timedelta(minutes=minute)
        return local.astimezone(UTC)

    clinic_id = stable_id("clinic")
    # RLS é forçado também para o proprietário não-superusuário.
    await session.execute(text("SELECT set_config('clinia.clinic_id', :id, true)"), {"id": str(clinic_id)})

    def add(model, key: str | None = None, **values):
        row = model(clinic_id=clinic_id, **values)
        if key:
            row.id = stable_id(key)
        session.add(row)
        return row

    session.add(
        Clinic(
            id=clinic_id,
            name="Clínica Florescer",
            slug=CLINIC_SLUG,
            address="Rua das Acácias, 120 · Boa Vista, Recife — endereço fictício",
            phone="8130000100",
            timezone=TIMEZONE,
        )
    )
    await session.flush()

    password_hash = hash_password(password)
    for key, name, email, role, job_title in USERS:
        add(User, key, name=name, email=email, role=role, job_title=job_title, password_hash=password_hash)
    for name in INSURANCES:
        add(Insurance, f"insurance-{name}", name=name)
    for name in SPECIALTIES:
        add(Specialty, f"specialty-{name}", name=name)
    for weekday, start, end in CLINIC_HOURS:
        add(ClinicHour, weekday=weekday, starts_at=_time(start), ends_at=_time(end))
    for index, (name, insurance) in enumerate(PATIENTS, start=1):
        add(
            Patient,
            f"patient-{index}",
            name=name,
            phone=f"81900000{100 + index}",
            insurance=insurance,
            administrative_notes="Prefere contato pelo WhatsApp no período da manhã. Registro fictício."
            if index == 1
            else "",
        )
    for key, name, _specialty, color, _availability in PROFESSIONALS:
        add(Professional, key, name=name, color=color)
    await session.flush()
    for key, _name, specialty, _color, availability in PROFESSIONALS:
        session.add(
            ProfessionalSpecialty(
                clinic_id=clinic_id,
                professional_id=stable_id(key),
                specialty_id=stable_id(f"specialty-{specialty}"),
            )
        )
        for weekday, start, end in availability:
            add(
                ProfessionalAvailability,
                professional_id=stable_id(key),
                weekday=weekday,
                starts_at=_time(start),
                ends_at=_time(end),
            )
    for title, category, content in KNOWLEDGE:
        add(KnowledgeDocument, f"knowledge-{title}", title=title, category=category, content=content)
    await session.flush()

    blocked: dict[tuple[str, date], list[tuple[int, int]]] = {}
    for index, (pro, offset, start, end, reason) in enumerate(BLOCKS, start=1):
        day = today + timedelta(days=offset)
        blocked.setdefault((pro, day), []).append((_minutes(start), _minutes(end)))
        add(
            CalendarEntry,
            f"block-{index}",
            professional_id=stable_id(pro),
            kind="block",
            starts_at=at(day, _minutes(start)),
            ends_at=at(day, _minutes(end)),
            status="bloqueado",
            reason=reason,
            created_by=stable_id("user-marina"),
        )

    def audit(actor: str | None, when: datetime, event_type: str, entity_type: str, entity: uuid.UUID, **details):
        add(
            AuditEvent,
            actor_id=stable_id(actor) if actor else None,
            created_at=when,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity,
            details=details,
        )

    now_minute = now.hour * 60 + now.minute
    anchor_minute = _minutes("11:30")
    busy_patients: set[tuple[int, date, int]] = set()
    for offset in range(-65, 13):
        day = today + timedelta(days=offset)
        for pro_index, (pro, _name, specialty, _color, availability) in enumerate(PROFESSIONALS):
            position = 0
            for weekday, slot_start, slot_end in availability:
                if weekday != _js_weekday(day):
                    continue
                for start in range(_minutes(slot_start), _minutes(slot_end) - 29, 60):
                    index = position
                    position += 1
                    if offset > 0 and (index + offset + pro_index) % 3 == 0:
                        continue  # mantém horários futuros realmente livres
                    if any(start < b_end and start + 30 > b_start for b_start, b_end in blocked.get((pro, day), [])):
                        continue
                    numeric = (offset + 65) * 13 + pro_index * 7 + index
                    patient = numeric % len(PATIENTS) + 1
                    # A consulta-âncora da Ana (hoje, 11:30, Dra. Clara) ocupa este horário.
                    if offset == 0 and start == anchor_minute and (pro == "pro-clara" or patient == 1):
                        continue
                    ended = offset < 0 or (offset == 0 and start + 30 <= now_minute)
                    if ended:
                        status = (
                            "cancelada" if numeric % 13 == 0
                            else "falta" if numeric % 11 == 0
                            else "agendada" if numeric % 17 == 0
                            else "realizada"
                        )  # fmt: skip
                    else:
                        status = "agendada" if numeric % 3 == 0 else "confirmada"
                    if status != "cancelada":
                        if (patient, day, start) in busy_patients:
                            continue
                        busy_patients.add((patient, day, start))
                    key = f"appt-{offset + 65}-{pro_index}-{index}"
                    created_day = today - timedelta(days=numeric % 7 + 1) if offset > 0 else day - timedelta(days=3)
                    created_at = at(created_day, 540)
                    creator = "user-marina" if numeric % 2 else "user-rafael"
                    cancel_reason = ""
                    if status == "cancelada":
                        cancel_reason = (
                            "Solicitação do paciente." if numeric % 2 else "Reorganização de horário solicitada."
                        )
                    entry = add(
                        CalendarEntry,
                        key,
                        created_at=created_at,
                        professional_id=stable_id(pro),
                        patient_id=stable_id(f"patient-{patient}"),
                        specialty_id=stable_id(f"specialty-{specialty}"),
                        kind="appointment",
                        starts_at=at(day, start),
                        ends_at=at(day, start + 30),
                        status=status,
                        reason=cancel_reason,
                        created_by=stable_id(creator),
                    )
                    audit(creator, created_at, "appointment.create", "appointment", entry.id,
                          description="Consulta cadastrada.")  # fmt: skip
                    if status != "agendada":
                        outcome = status in ("realizada", "falta")
                        when = at(today if offset > 0 else day, start + 30 if outcome else 450)
                        audit("user-marina" if numeric % 2 else "user-beatriz", max(when, created_at),
                              f"appointment.{status}", "appointment", entry.id,
                              description=f"Situação registrada: {status}.")  # fmt: skip

    anchor_created = at(today - timedelta(days=2), 840)
    anchor = add(
        CalendarEntry,
        "appt-ana",
        created_at=anchor_created,
        professional_id=stable_id("pro-clara"),
        patient_id=stable_id("patient-1"),
        specialty_id=stable_id("specialty-Cardiologia"),
        kind="appointment",
        starts_at=at(today, anchor_minute),
        ends_at=at(today, anchor_minute + 30),
        status="agendada",
        created_by=stable_id("user-marina"),
    )
    audit("user-marina", anchor_created, "appointment.create", "appointment", anchor.id,
          description="Consulta agendada pela recepção.")  # fmt: skip
    await session.flush()

    # As conversas terminam 15–40 minutos antes de "agora", para nunca ficarem no futuro.
    conversations_end = now.astimezone(UTC) - timedelta(minutes=15)
    for index, (patient, status, assignee, reason, last_text) in enumerate(SCENARIOS):
        key = f"conversation-{index + 1}"
        base = conversations_end - timedelta(minutes=13 + (len(SCENARIOS) - index) * 3)

        def moment(extra: int, base: datetime = base) -> datetime:
            return base + timedelta(minutes=extra)

        conversation = add(
            Conversation,
            key,
            created_at=moment(0),
            patient_id=stable_id(f"patient-{patient}"),
            status=status,
            assignee_id=stable_id(assignee) if assignee else None,
            channel="simulator",
            contact_phone=f"5581900000{100 + patient}",
        )
        await session.flush()
        closed = status == "encerrada"
        chat = add(
            ConversationSession,
            f"{key}-session-1",
            created_at=moment(0),
            conversation_id=conversation.id,
            opened_at=moment(0),
            closed_at=moment(13) if closed else None,
        )
        await session.flush()

        def say(suffix: str, author: str, body: str, minute: int, user: str | None = None,
                key: str = key, chat: ConversationSession = chat, moment=moment) -> None:  # fmt: skip
            add(
                Message,
                f"{key}-{suffix}",
                created_at=moment(minute),
                session_id=chat.id,
                author=author,
                user_id=stable_id(user) if user else None,
                body=body,
                delivery="enviada",
                idempotency_key=f"seed-{key}-{suffix}",
            )

        say("m1", "paciente", "Olá, bom dia!", 0)
        say("m2", "ia", "Olá! Sou o assistente administrativo da Clínica Florescer. Como posso ajudar?", 1)
        handler = assignee or ("user-marina" if index % 2 else "user-beatriz")
        claimed = status in ("humano", "encerrada")
        if reason:
            say("handoff", "evento", f"Atendimento encaminhado à recepção: {reason.lower()}.", 2)
            add(
                HumanHandoff,
                f"{key}-handoff",
                created_at=moment(2),
                session_id=chat.id,
                reason=reason,
                requested_at=moment(2),
                claimed_at=moment(5) if claimed else None,
                resolved_at=moment(13) if closed else None,
                assignee_id=stable_id(handler) if claimed else None,
            )
            audit(None, moment(2), "conversation.request", "conversation", conversation.id,
                  description=f"Encaminhamento: {reason}.", sessionId=str(chat.id))  # fmt: skip
        if claimed:
            audit(handler, moment(5), "conversation.claim", "conversation", conversation.id,
                  description="Conversa assumida pela recepção.", sessionId=str(chat.id))  # fmt: skip
            say("human", "humano", "Bom dia! Sou da recepção e vou ajudar você com essa solicitação.", 7, handler)
        say("m3", "paciente", last_text, 10)
        if status == "ia":
            answer = (
                "Sim, a clínica atende pelo convênio Viva Saúde. Posso ajudar a agendar uma consulta?"
                if index == 1
                else "Atendemos de segunda a sexta das 08:00 às 18:00, sábados até 14:00 e domingos até 12:00."
            )
            say("m4", "ia", answer, 11)
        if closed:
            say("ended", "evento", "Atendimento encerrado pela recepção.", 13)
            audit(handler, moment(13), "conversation.close", "conversation", conversation.id,
                  description="Atendimento encerrado. Histórico preservado.", sessionId=str(chat.id))  # fmt: skip

    await session.flush()

    # Capacidade dos dias já encerrados, congelada com a escala atual (indicadores estáveis).
    from app.services.context import ClinicContext
    from app.services.scheduling.availability import record_history

    clinic = await session.get(Clinic, clinic_id)
    await record_history(ClinicContext(session=session, clinic=clinic, now=now.astimezone(UTC)), days=65)
    return clinic_id
