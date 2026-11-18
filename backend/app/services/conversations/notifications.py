"""Notificações automáticas ao paciente via conversa."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from app.core.events import get_event_bus

logger = logging.getLogger(__name__)


def register_appointment_subscribers(session_factory, hub, channel_registry_fn) -> None:
    """Registra assinantes de appointment.confirmed/rejected/cancelled."""
    bus = get_event_bus()

    async def _on_confirmed(event) -> None:
        await _notify(
            session_factory, hub, channel_registry_fn, event.payload, event_type="confirmed"
        )

    async def _on_rejected(event) -> None:
        await _notify(
            session_factory, hub, channel_registry_fn, event.payload, event_type="rejected"
        )

    async def _on_cancelled(event) -> None:
        if event.payload.get("cancelled_by", "") == "patient":
            return
        await _notify(
            session_factory, hub, channel_registry_fn, event.payload, event_type="cancelled"
        )

    bus.subscribe("appointment.confirmed", _on_confirmed)
    bus.subscribe("appointment.rejected", _on_rejected)
    bus.subscribe("appointment.cancelled", _on_cancelled)


async def _notify(
    session_factory,
    hub,
    channel_registry_fn,
    payload: dict,
    *,
    event_type: str,
) -> None:
    """Envia notificação de agendamento via conversa mais recente do paciente."""
    from sqlalchemy import select

    from app.models.conversation import Conversation, ConversationStatus
    from app.services.audit import record as audit_record
    from app.services.conversations.service import _send_system_message
    from app.services.conversations.templates import (
        appointment_cancelled_by_clinic,
        appointment_confirmed,
        appointment_rejected,
    )

    patient_id_str = payload.get("patient_id")
    clinic_id_str = payload.get("clinic_id")
    if not patient_id_str or not clinic_id_str:
        return

    try:
        patient_id = UUID(patient_id_str)
        clinic_id = UUID(clinic_id_str)
    except ValueError:
        return

    professional_name = payload.get("professional_name", "o profissional")
    starts_at_str = payload.get("starts_at")
    clinic_timezone = payload.get("clinic_timezone", "America/Sao_Paulo")
    clinic_address = payload.get("clinic_address")

    if not starts_at_str:
        return

    try:
        starts_at = datetime.fromisoformat(starts_at_str)
    except ValueError:
        return

    if event_type == "confirmed":
        text = appointment_confirmed(
            professional_name=professional_name,
            starts_at=starts_at,
            clinic_timezone=clinic_timezone,
            clinic_address=clinic_address,
        )
    elif event_type == "rejected":
        text = appointment_rejected(
            professional_name=professional_name,
            starts_at=starts_at,
            clinic_timezone=clinic_timezone,
        )
    else:
        text = appointment_cancelled_by_clinic(
            professional_name=professional_name,
            starts_at=starts_at,
            clinic_timezone=clinic_timezone,
            clinic_address=clinic_address,
        )

    async with session_factory() as session:
        try:
            result = await session.execute(
                select(Conversation)
                .where(
                    Conversation.clinic_id == clinic_id,
                    Conversation.patient_id == patient_id,
                    Conversation.status != ConversationStatus.CLOSED,
                )
                .order_by(Conversation.last_message_at.desc().nullslast())
                .limit(1)
            )
            conv = result.scalar_one_or_none()

            if conv is None:
                logger.info(
                    "appointment_notification_no_conversation",
                    extra={"patient_id": str(patient_id), "event_type": event_type},
                )
                await audit_record(
                    session,
                    clinic_id=clinic_id,
                    actor_type="system",
                    action=f"appointment_notification_skipped.{event_type}",
                    entity_type="patient",
                    entity_id=patient_id,
                    data={"reason": "no_open_conversation"},
                )
                await session.commit()
                return

            channel = channel_registry_fn(conv.channel)
            if channel is None:
                logger.warning(
                    "appointment_notification_no_channel",
                    extra={"channel": conv.channel, "event_type": event_type},
                )
                return

            await _send_system_message(session, hub, channel, conv, text)
            await session.commit()

        except Exception as exc:
            logger.error(
                "appointment_notification_error",
                extra={"event_type": event_type},
                exc_info=exc,
            )
            try:
                await audit_record(
                    session,
                    clinic_id=clinic_id,
                    actor_type="system",
                    action=f"appointment_notification_error.{event_type}",
                    entity_type="patient",
                    entity_id=patient_id,
                    data={"error": str(exc)},
                )
                await session.commit()
            except Exception:
                pass
