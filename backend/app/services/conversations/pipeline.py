"""Orquestrador de mensagens inbound."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.core.events import DomainEvent, get_event_bus
from app.models.conversation import (
    Conversation,
    ConversationStatus,
    DeliveryStatus,
    Message,
    MessageDirection,
    MessageSenderType,
)
from app.repositories.conversation import conversation_repo
from app.repositories.patient import patient_repo

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.config import Settings
    from app.services.channels.base import InboundMessage
    from app.services.realtime.hub import RealtimeHub

logger = logging.getLogger(__name__)

_conv_locks: dict[UUID, asyncio.Lock] = {}


def _get_lock(conv_id: UUID) -> asyncio.Lock:
    if conv_id not in _conv_locks:
        _conv_locks[conv_id] = asyncio.Lock()
    return _conv_locks[conv_id]


async def handle_inbound(
    msg: InboundMessage,
    session: AsyncSession,
    hub: RealtimeHub,
    agent: Any,
    settings: Settings,
    channel_adapter: Any,
) -> None:
    """
    Processa uma mensagem inbound.
    Usar session.flush() para que testes de integração possam reverter via rollback.
    """
    # a. Deduplicação por external_id
    if msg.external_id:
        dup = await session.execute(
            select(Message).where(Message.external_id == msg.external_id).limit(1)
        )
        if dup.scalar_one_or_none() is not None:
            logger.info("duplicate_message_ignored external_id=%s", msg.external_id)
            return

    # b. Resolver clínica
    clinic = await _resolve_clinic(session, msg)
    if clinic is None:
        logger.warning("clinic_not_found channel_account_id=%s", msg.channel_account_id)
        return

    clinic_id = clinic.id

    # c. Busca ou cria conversa, vincula paciente
    conv = await conversation_repo.get_open_by_phone(
        session, msg.from_phone, msg.channel, clinic_id
    )
    is_new_conversation = conv is None

    if conv is None:
        conv = Conversation(
            clinic_id=clinic_id,
            channel=msg.channel,
            contact_phone=msg.from_phone,
            contact_name=msg.from_name,
            status=ConversationStatus.BOT,
            last_message_at=msg.received_at,
        )
        session.add(conv)
        await session.flush()

    if msg.from_name and not conv.contact_name:
        conv.contact_name = msg.from_name
    conv.last_message_at = msg.received_at

    if conv.patient_id is None:
        patient = await patient_repo.get_by_phone(session, msg.from_phone, clinic_id)
        if patient:
            conv.patient_id = patient.id

    await session.flush()

    # d. Salvar mensagem inbound
    inbound_msg = Message(
        clinic_id=clinic_id,
        conversation_id=conv.id,
        direction=MessageDirection.INBOUND,
        sender_type=MessageSenderType.PATIENT,
        content=msg.text,
        external_id=msg.external_id,
        delivery_status=DeliveryStatus.DELIVERED,
        metadata_={},
    )
    session.add(inbound_msg)
    await session.flush()

    # Publicar eventos de conversa
    if is_new_conversation:
        await get_event_bus().publish(DomainEvent(
            name="conversation.created",
            payload={
                "id": str(conv.id),
                "clinic_id": str(clinic_id),
                "channel": conv.channel,
                "contact_phone": conv.contact_phone,
                "status": conv.status,
            },
        ))
        await hub.publish(f"clinic:{clinic_id}", {
            "type": "conversation.created",
            "data": {
                "id": str(conv.id),
                "channel": conv.channel,
                "contact_phone": conv.contact_phone,
                "status": conv.status,
            },
        })
    else:
        await hub.publish(f"clinic:{clinic_id}", {
            "type": "conversation.updated",
            "data": {"id": str(conv.id), "last_message_at": msg.received_at.isoformat()},
        })

    await hub.publish(f"clinic:{clinic_id}", {
        "type": "message.created",
        "data": {
            "id": str(inbound_msg.id),
            "conversation_id": str(conv.id),
            "direction": "inbound",
            "sender_type": "patient",
            "content": msg.text,
            "created_at": inbound_msg.created_at.isoformat() if inbound_msg.created_at else None,
        },
    })

    sim_topic = f"simulator:{clinic_id}:{msg.from_phone}"
    await hub.publish(sim_topic, {
        "type": "message.created",
        "data": {
            "id": str(inbound_msg.id),
            "direction": "inbound",
            "sender_type": "patient",
            "content": msg.text,
        },
    })

    # e. Aviso de privacidade no primeiro contato
    settings_obj = _get_clinic_settings(clinic)
    patient_ref = await patient_repo.get_by_phone(session, msg.from_phone, clinic_id)
    if patient_ref is None or patient_ref.privacy_notice_sent_at is None:
        privacy_text = settings_obj.get("privacy_notice_text") if settings_obj else None
        if privacy_text and is_new_conversation:
            await _send_outbound(
                session, hub, channel_adapter, conv, privacy_text,
                metadata_={"privacy_notice": True},
            )
            if patient_ref:
                patient_ref.privacy_notice_sent_at = datetime.now(UTC)
                await session.flush()

    # f. Não chamar o agente em waiting_human / human
    if conv.status in (ConversationStatus.WAITING_HUMAN, ConversationStatus.HUMAN):
        if conv.status == ConversationStatus.WAITING_HUMAN:
            handoff_text = settings_obj.get("handoff_message_text") if settings_obj else None
            if handoff_text:
                from sqlalchemy import func

                count_q = await session.execute(
                    select(func.count()).select_from(Message).where(
                        Message.conversation_id == conv.id,
                        Message.direction == MessageDirection.OUTBOUND,
                        Message.metadata_["handoff_notice"].as_boolean() == True,  # noqa: E712
                    )
                )
                if (count_q.scalar_one() or 0) == 0:
                    await _send_outbound(
                        session, hub, channel_adapter, conv, handoff_text,
                        metadata_={"handoff_notice": True},
                    )
        return

    # g. Montar contexto e chamar o agente
    async with _get_lock(conv.id):
        await _run_agent(session, hub, channel_adapter, conv, clinic, msg, settings, agent)


async def _resolve_clinic(session: AsyncSession, msg: InboundMessage) -> Any:
    if msg.channel == "simulator":
        from app.repositories.clinic import clinic_repo

        return await clinic_repo.get_by_slug(session, msg.channel_account_id)
    else:
        from app.models.clinic import Clinic

        result = await session.execute(
            select(Clinic).where(Clinic.whatsapp_phone_number_id == msg.channel_account_id)
        )
        return result.scalar_one_or_none()


def _get_clinic_settings(clinic: Any) -> dict:
    return clinic.settings or {}


async def _send_outbound(
    session: AsyncSession,
    hub: RealtimeHub,
    channel_adapter: Any,
    conv: Conversation,
    text: str,
    metadata_: dict | None = None,
) -> Message:
    """Salva mensagem outbound, envia pelo canal e publica no hub."""
    external_id, delivery_status = await channel_adapter.send(conv, text)

    out_msg = Message(
        clinic_id=conv.clinic_id,
        conversation_id=conv.id,
        direction=MessageDirection.OUTBOUND,
        sender_type=MessageSenderType.AGENT,
        content=text,
        external_id=external_id,
        delivery_status=delivery_status,
        metadata_=metadata_ or {},
    )
    session.add(out_msg)
    await session.flush()

    await hub.publish(f"clinic:{conv.clinic_id}", {
        "type": "message.created",
        "data": {
            "id": str(out_msg.id),
            "conversation_id": str(conv.id),
            "direction": "outbound",
            "sender_type": "agent",
            "content": text,
        },
    })
    return out_msg


async def _run_agent(
    session: AsyncSession,
    hub: RealtimeHub,
    channel_adapter: Any,
    conv: Conversation,
    clinic: Any,
    msg: InboundMessage,
    settings: Settings,
    agent: Any,
) -> None:
    """Monta AgentContext, chama agente e salva resposta."""
    from zoneinfo import ZoneInfo

    from app.schemas.clinic import ClinicSettingsSchema
    from app.services.ai.port import AgentContext, MessageContext
    from app.services.ai.tools import ALL_TOOLS
    from app.services.ai.tools.base import ToolRegistry, ToolScope

    clinic_settings = ClinicSettingsSchema.model_validate(clinic.settings or {})
    tz = ZoneInfo(clinic.timezone)

    msgs_result = await session.execute(
        select(Message)
        .where(Message.conversation_id == conv.id)
        .order_by(Message.created_at.desc())
        .limit(20)
    )
    recent_msgs = list(reversed(msgs_result.scalars().all()))
    last_messages = [
        MessageContext(
            role="assistant" if m.direction == "outbound" else "user",
            content=m.content,
        )
        for m in recent_msgs
    ]

    patient_summary = None
    if conv.patient_id:
        from app.models.patient import Patient

        patient = await session.get(Patient, conv.patient_id)
        if patient:
            patient_summary = f"Nome: {patient.name}, Telefone: {patient.phone}"

    context = AgentContext(
        clinic_name=clinic.name,
        clinic_address=clinic.address,
        clinic_phone=clinic.phone,
        clinic_timezone=clinic.timezone,
        now_local=datetime.now(UTC).astimezone(tz),
        conversation_id=conv.id,
        contact_phone=msg.from_phone,
        contact_name=msg.from_name or conv.contact_name,
        patient_summary=patient_summary,
        last_messages=last_messages,
    )

    scope = ToolScope(
        clinic_id=conv.clinic_id,
        clinic_timezone=clinic.timezone,
        conversation_id=conv.id,
        contact_phone=msg.from_phone,
        min_booking_notice_hours=clinic_settings.min_booking_notice_hours,
        booking_window_days=clinic_settings.booking_window_days,
        min_cancel_notice_hours=clinic_settings.min_cancel_notice_hours,
        patient_id=conv.patient_id,
    )

    registry = ToolRegistry(ALL_TOOLS, scope, session)

    try:
        reply = await asyncio.wait_for(agent.respond(context, registry), timeout=30.0)
    except Exception as exc:
        logger.error("agent_error exc=%s", exc, exc_info=True)
        reply_text = "Desculpe, ocorreu um erro. Vou transferir para um atendente."
        await _send_outbound(session, hub, channel_adapter, conv, reply_text)
        from app.services.conversations.handoff import request_handoff

        with contextlib.suppress(Exception):
            await request_handoff(
                session,
                clinic_id=conv.clinic_id,
                conversation_id=conv.id,
                reason=f"agent_error: {exc}",
                requested_by="agent",
            )
        return

    tool_meta = [
        {
            "name": tc.name,
            "args": tc.args,
            "result_summary": tc.result_summary,
            "duration_ms": tc.duration_ms,
        }
        for tc in reply.tool_calls
    ]
    await _send_outbound(
        session, hub, channel_adapter, conv, reply.text,
        metadata_={"tool_calls": tool_meta},
    )
