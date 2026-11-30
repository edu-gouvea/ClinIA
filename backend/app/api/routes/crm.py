"""Rotas do CRM: finas, uma transação por comando. As regras ficam nos services."""

import uuid
from datetime import date
from functools import partial

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_agent_limits, get_channel_bridge, get_context, get_llm
from app.schemas.api import (
    AppointmentIn,
    AppointmentStatusIn,
    AssistantIn,
    BlockIn,
    ClinicIn,
    Created,
    KnowledgeIn,
    MessageIn,
    PatientIn,
    ProfessionalIn,
    WeekSlotIn,
)
from app.services import registry, snapshot
from app.services.ai import agents
from app.services.ai.agents import Limits
from app.services.ai.llm import LLMProvider
from app.services.context import ClinicContext, parse_time
from app.services.conversations import service as conversations
from app.services.conversations.channel import ChannelBridge
from app.services.scheduling import appointments, availability

router = APIRouter(tags=["crm"])


def _created(row) -> Created:
    return Created(id=str(row.id))


def _slots(items: list[WeekSlotIn]) -> list[tuple[int, str, str]]:
    return [(item.day, item.start, item.end) for item in items]


def _appointment(body: AppointmentIn) -> appointments.AppointmentInput:
    return appointments.AppointmentInput(
        body.patient_id, body.professional_id, body.specialty, body.date, parse_time(body.start), body.duration,
        body.status,
    )  # fmt: skip


def _block(body: BlockIn) -> appointments.BlockInput:
    return appointments.BlockInput(
        body.professional_id, body.date, parse_time(body.start), parse_time(body.end), body.reason
    )


@router.get("/snapshot")
async def get_snapshot(ctx: ClinicContext = Depends(get_context)) -> dict:
    return await snapshot.build(ctx)


@router.get("/availability")
async def get_availability(
    professional_id: uuid.UUID = Query(alias="professionalId"),
    day: date = Query(alias="date"),
    duration: int = Query(30, ge=15, le=240),
    patient_id: uuid.UUID | None = Query(None, alias="patientId"),
    exclude: uuid.UUID | None = Query(None, alias="excludeAppointmentId"),
    ctx: ClinicContext = Depends(get_context),
) -> dict:
    slots = await availability.free_slots(ctx, professional_id, day, duration, patient_id=patient_id, exclude=exclude)
    return {"date": day.isoformat(), "slots": slots}


# ── agenda ───────────────────────────────────────────────────────────────────
@router.post("/appointments", status_code=201)
async def create_appointment(body: AppointmentIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await appointments.create_appointment(ctx, _appointment(body)))


@router.put("/appointments/{appointment_id}")
async def reschedule_appointment(
    appointment_id: uuid.UUID, body: AppointmentIn, ctx: ClinicContext = Depends(get_context)
) -> Created:
    return _created(await appointments.reschedule_appointment(ctx, appointment_id, _appointment(body)))


@router.post("/appointments/{appointment_id}/status")
async def set_appointment_status(
    appointment_id: uuid.UUID, body: AppointmentStatusIn, ctx: ClinicContext = Depends(get_context)
) -> Created:
    return _created(await appointments.set_status(ctx, appointment_id, body.status, body.reason))


@router.post("/blocks", status_code=201)
async def create_block(body: BlockIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await appointments.save_block(ctx, _block(body)))


@router.put("/blocks/{block_id}")
async def update_block(block_id: uuid.UUID, body: BlockIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await appointments.save_block(ctx, _block(body), block_id))


@router.delete("/blocks/{block_id}", status_code=204)
async def delete_block(block_id: uuid.UUID, ctx: ClinicContext = Depends(get_context)) -> None:
    await appointments.delete_block(ctx, block_id)


# ── cadastros ────────────────────────────────────────────────────────────────
def _patient(body: PatientIn) -> registry.PatientInput:
    return registry.PatientInput(body.name, body.phone, body.insurance, body.notes, body.allow_shared_phone)


@router.post("/patients", status_code=201)
async def create_patient(body: PatientIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await registry.save_patient(ctx, _patient(body)))


@router.put("/patients/{patient_id}")
async def update_patient(patient_id: uuid.UUID, body: PatientIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await registry.save_patient(ctx, _patient(body), patient_id))


def _professional(body: ProfessionalIn) -> registry.ProfessionalInput:
    return registry.ProfessionalInput(body.name, body.specialties, body.active, body.color, _slots(body.availability))


@router.post("/professionals", status_code=201)
async def create_professional(body: ProfessionalIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await registry.save_professional(ctx, _professional(body)))


@router.put("/professionals/{professional_id}")
async def update_professional(
    professional_id: uuid.UUID, body: ProfessionalIn, ctx: ClinicContext = Depends(get_context)
) -> Created:
    return _created(await registry.save_professional(ctx, _professional(body), professional_id))


@router.put("/clinic")
async def update_clinic(body: ClinicIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    data = registry.ClinicInput(
        body.name, body.address, body.phone, body.timezone, body.insurance, body.specialties, _slots(body.hours)
    )
    await registry.save_clinic(ctx, data)
    return Created(id=str(ctx.clinic_id))


@router.post("/knowledge", status_code=201)
async def create_knowledge(body: KnowledgeIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await registry.save_knowledge(ctx, body.title, body.category, body.content, body.archived))


@router.put("/knowledge/{doc_id}")
async def update_knowledge(doc_id: uuid.UUID, body: KnowledgeIn, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await registry.save_knowledge(ctx, body.title, body.category, body.content, body.archived, doc_id))


# ── conversas ────────────────────────────────────────────────────────────────
@router.post("/conversations/{conversation_id}/claim")
async def claim_conversation(conversation_id: uuid.UUID, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await conversations.claim(ctx, conversation_id))


@router.post("/conversations/{conversation_id}/return")
async def return_conversation(conversation_id: uuid.UUID, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await conversations.give_back(ctx, conversation_id))


@router.post("/conversations/{conversation_id}/close")
async def close_conversation(conversation_id: uuid.UUID, ctx: ClinicContext = Depends(get_context)) -> Created:
    return _created(await conversations.close(ctx, conversation_id))


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageIn,
    ctx: ClinicContext = Depends(get_context),
    bridge: ChannelBridge | None = Depends(get_channel_bridge),
) -> dict:
    """Grava a mensagem como pendente; o envio pelo canal roda depois do commit e avisa pelo tempo real."""
    message, should_send = await conversations.send(ctx, conversation_id, body.text, body.message_id)
    if should_send and bridge is not None:
        ctx.after_commit.append(partial(bridge.deliver, ctx.clinic_id, message.id))
    return {"id": message.idempotency_key, "delivery": message.delivery, "attempts": message.attempts}


# ── assistente interno ───────────────────────────────────────────────────────
@router.post("/assistant")
async def ask_assistant(
    body: AssistantIn,
    ctx: ClinicContext = Depends(get_context),
    provider: LLMProvider = Depends(get_llm),
    limits: Limits = Depends(get_agent_limits),
) -> dict:
    """Pergunta ao assistente. As propostas devolvidas só valem depois de confirmadas na tela."""
    answer = await agents.ask_assistant(
        ctx,
        provider,
        body.question,
        context=body.context,
        period=body.period,
        conversation_id=body.conversation_id,
        limits=limits,
    )
    entry = answer.entry
    return {
        "entry": {
            "id": str(entry.id),
            "question": entry.question,
            "answer": entry.answer,
            "context": entry.context,
            "period": entry.period,
            "at": ctx.local(entry.created_at).isoformat(timespec="seconds"),
            "links": entry.links,
        },
        "proposals": answer.proposals,
    }
