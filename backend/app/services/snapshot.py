"""Estado inicial da clínica no formato que o CRM consome (``DemoState`` em ``src/lib/types.ts``).

Datas e horas saem como hora de parede da clínica; instantes saem em ISO 8601 com o deslocamento.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.models import AssistantEntry
from app.repositories import calendar as calendar_repo
from app.repositories import catalog as catalog_repo
from app.repositories import conversations as conversations_repo
from app.services.context import ClinicContext, display_phone, format_time
from app.services.scheduling import availability

if TYPE_CHECKING:
    from datetime import datetime

    from app.models import AuditEvent

AI_AUTHOR = "ia"


def _instant(ctx: ClinicContext, moment: datetime) -> str:
    return ctx.local(moment).isoformat(timespec="seconds")


def _hhmm(ctx: ClinicContext, moment: datetime) -> str:
    local = ctx.local(moment)
    return format_time(local.hour * 60 + local.minute)


def _event(ctx: ClinicContext, row: AuditEvent) -> dict[str, Any]:
    details = dict(row.details or {})
    event = {
        "id": str(row.id),
        "at": _instant(ctx, row.created_at),
        "authorId": details.pop("authorId", None) or (str(row.actor_id) if row.actor_id else AI_AUTHOR),
        "type": row.event_type,
        "description": details.pop("description", ""),
    }
    event.update({key: value for key, value in details.items() if key in ("previousStart", "newStart", "sessionId")})
    return event


async def build(ctx: ClinicContext) -> dict[str, Any]:
    session, clinic_id = ctx.session, ctx.clinic_id
    await availability.record_history(ctx)

    specialties = await catalog_repo.list_specialties(session, clinic_id)
    specialty_names = {row.id: row.name for row in specialties}
    links: dict[Any, list[str]] = defaultdict(list)
    for link in await catalog_repo.specialty_links(session, clinic_id):
        if link.active:
            links[link.professional_id].append(specialty_names[link.specialty_id])
    hours: dict[Any, list[dict]] = defaultdict(list)
    for row in await calendar_repo.professional_hours(session, clinic_id):
        hours[row.professional_id].append(
            {"day": row.weekday, "start": row.starts_at.strftime("%H:%M"), "end": row.ends_at.strftime("%H:%M")}
        )

    events: dict[Any, list[dict]] = defaultdict(list)
    for row in await conversations_repo.audit_events(session, clinic_id, ("appointment", "conversation")):
        events[row.entity_id].append(_event(ctx, row))

    appointments, blocks = [], []
    for entry in await calendar_repo.all_entries(session, clinic_id):
        local = ctx.local(entry.starts_at)
        if entry.kind == "block":
            if entry.status == "bloqueado":
                blocks.append(
                    {
                        "id": str(entry.id),
                        "professionalId": str(entry.professional_id),
                        "date": local.date().isoformat(),
                        "start": _hhmm(ctx, entry.starts_at),
                        "end": _hhmm(ctx, entry.ends_at),
                        "reason": entry.reason,
                    }
                )
            continue
        item = {
            "id": str(entry.id),
            "patientId": str(entry.patient_id),
            "professionalId": str(entry.professional_id),
            "specialty": specialty_names[entry.specialty_id],
            "date": local.date().isoformat(),
            "start": _hhmm(ctx, entry.starts_at),
            "duration": int((entry.ends_at - entry.starts_at).total_seconds() // 60),
            "status": entry.status,
            "events": events.get(entry.id, []),
        }
        if entry.status == "cancelada":
            item["cancelReason"] = entry.reason or "Motivo não informado."
        appointments.append(item)

    sessions = defaultdict(list)
    for row in await conversations_repo.list_sessions(session, clinic_id):
        sessions[row.conversation_id].append(row)
    messages = defaultdict(list)
    for row in await conversations_repo.list_messages(session, clinic_id):
        message = {
            "id": row.idempotency_key,
            "author": row.author,
            "text": row.body,
            "at": _instant(ctx, row.created_at),
            "delivery": row.delivery,
            "sessionId": str(row.session_id),
        }
        if row.user_id:
            message["authorId"] = str(row.user_id)
        if row.author == "humano":
            message["attempts"] = max(1, row.attempts)
        messages[row.session_id].append(message)
    handoffs = defaultdict(list)
    for row in await conversations_repo.list_handoffs(session, clinic_id):
        handoffs[row.session_id].append(row)

    conversations = []
    for row in await conversations_repo.list_conversations(session, clinic_id):
        own = sessions.get(row.id, [])
        if not own:
            continue
        current = next((s for s in own if s.closed_at is None), own[-1])
        item = {
            "id": str(row.id),
            "patientId": str(row.patient_id),
            "status": row.status,
            "assigneeId": str(row.assignee_id) if row.assignee_id else None,
            "sessionId": str(current.id),
            "messages": [m for s in own for m in messages.get(s.id, [])],
            "events": events.get(row.id, []),
        }
        requests = handoffs.get(current.id, [])
        # Devolvida à IA: o encaminhamento já foi resolvido e não descreve mais a conversa.
        pending = [h for h in requests if h.resolved_at is None or row.status == "encerrada"]
        if pending:
            item["reason"] = pending[-1].reason
            item["requestedAt"] = _instant(ctx, pending[-1].requested_at)
            for event in item["events"]:
                if event.get("sessionId") == item["sessionId"]:
                    event["requestedAt"] = item["requestedAt"]
        conversations.append(item)

    history: dict[str, dict[str, list]] = defaultdict(dict)
    for row in await calendar_repo.availability_history(session, clinic_id):
        history[row.day.isoformat()][str(row.professional_id)] = row.intervals

    assistant = []
    if ctx.actor:
        query = select(AssistantEntry).where(
            AssistantEntry.clinic_id == clinic_id, AssistantEntry.user_id == ctx.actor.id
        )
        for row in await session.scalars(query.order_by(AssistantEntry.created_at, AssistantEntry.id)):
            assistant.append(
                {
                    "id": str(row.id),
                    "question": row.question,
                    "answer": row.answer,
                    "context": row.context,
                    "period": row.period,
                    "at": _instant(ctx, row.created_at),
                    "links": row.links,
                }
            )

    return {
        "version": 1,
        "referenceDate": ctx.today.isoformat(),
        "now": _instant(ctx, ctx.now),
        "currentUserId": str(ctx.actor.id) if ctx.actor else "",
        "clinic": {
            "name": ctx.clinic.name,
            "address": ctx.clinic.address,
            "phone": display_phone(ctx.clinic.phone),
            "timezone": ctx.clinic.timezone,
            "insurance": [r.name for r in await catalog_repo.list_insurances(session, clinic_id) if r.active],
            "specialties": [row.name for row in specialties if row.active],
            "hours": [
                {"day": r.weekday, "start": r.starts_at.strftime("%H:%M"), "end": r.ends_at.strftime("%H:%M")}
                for r in await calendar_repo.clinic_hours(session, clinic_id)
            ],
        },
        "users": [
            {"id": str(u.id), "name": u.name, "role": u.job_title, "access": u.role}
            for u in await catalog_repo.list_users(session, clinic_id)
        ],
        "patients": [
            {
                "id": str(p.id),
                "name": p.name,
                "phone": display_phone(p.phone),
                "insurance": p.insurance,
                "notes": p.administrative_notes,
            }
            for p in await catalog_repo.list_patients(session, clinic_id)
        ],
        "professionals": [
            {
                "id": str(p.id),
                "name": p.name,
                "specialties": links.get(p.id, []),
                "active": p.active,
                "color": p.color,
                "availability": hours.get(p.id, []),
            }
            for p in await catalog_repo.list_professionals(session, clinic_id)
        ],
        "blocks": blocks,
        "appointments": appointments,
        "conversations": conversations,
        "knowledge": [
            {"id": str(k.id), "title": k.title, "category": k.category, "content": k.content, "archived": k.archived}
            for k in await catalog_repo.list_knowledge(session, clinic_id)
        ],
        "assistantHistory": assistant,
        "availabilityHistory": history,
    }
