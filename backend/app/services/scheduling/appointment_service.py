"""Serviço de operações de agendamento."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.events import DomainEvent, get_event_bus
from app.models.appointment import Appointment, AppointmentSource, AppointmentStatus, PaymentType
from app.repositories.appointment import appointment_repo
from app.services.scheduling.appointment_states import InvalidTransitionError, apply_transition

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


async def create_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
    professional_id: UUID,
    specialty_id: UUID,
    starts_at: datetime,
    payment_type: str,
    timezone: str,
    min_booking_notice_hours: int = 2,
    insurance_id: UUID | None = None,
    notes: str | None = None,
    source: str = AppointmentSource.DASHBOARD,
) -> Appointment:
    from app.repositories.insurance import insurance_repo
    from app.repositories.patient import patient_repo
    from app.repositories.professional import professional_repo
    from app.repositories.specialty import specialty_repo
    from app.services.scheduling.service import is_slot_available

    patient = await patient_repo.get(session, patient_id, clinic_id)
    if patient is None:
        raise NotFoundError("Paciente não encontrado.")

    professional = await professional_repo.get(session, professional_id, clinic_id)
    if professional is None:
        raise NotFoundError("Profissional não encontrado.")

    specialty = await specialty_repo.get(session, specialty_id, clinic_id)
    if specialty is None:
        raise NotFoundError("Especialidade não encontrada.")

    if payment_type == PaymentType.INSURANCE:
        if insurance_id is None:
            raise BusinessRuleError("Convênio obrigatório para pagamento por plano.")
        ins = await insurance_repo.get(session, insurance_id, clinic_id)
        if ins is None:
            raise NotFoundError("Convênio não encontrado.")

    slot_ok = await is_slot_available(
        session, clinic_id, professional_id, starts_at, timezone, min_booking_notice_hours
    )
    if not slot_ok:
        raise BusinessRuleError("Slot não disponível para agendamento.")

    duration = professional.appointment_duration_minutes
    ends_at = starts_at + timedelta(minutes=duration)

    appt = Appointment(
        clinic_id=clinic_id,
        patient_id=patient_id,
        professional_id=professional_id,
        specialty_id=specialty_id,
        specialty_name=specialty.name,
        starts_at=starts_at,
        ends_at=ends_at,
        status=AppointmentStatus.PENDING,
        payment_type=payment_type,
        insurance_id=insurance_id,
        source=source,
        notes=notes,
    )
    session.add(appt)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Slot já ocupado (conflito de horário).") from exc

    await get_event_bus().publish(DomainEvent(
        name="appointment.created",
        payload={
            "id": str(appt.id),
            "clinic_id": str(clinic_id),
            "patient_id": str(patient_id),
        },
    ))
    return appt


async def _apply_action(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    action: str,
    *,
    decided_by_user_id: UUID | None = None,
    cancellation_reason: str | None = None,
) -> Appointment:
    appt = await appointment_repo.get(session, appointment_id, clinic_id)
    if appt is None:
        raise NotFoundError("Agendamento não encontrado.")
    try:
        new_status = apply_transition(appt.status, action)
    except InvalidTransitionError as exc:
        raise BusinessRuleError(str(exc)) from exc

    appt.status = new_status
    appt.decided_by_user_id = decided_by_user_id
    appt.decided_at = datetime.now(UTC)
    if cancellation_reason:
        appt.cancellation_reason = cancellation_reason
    await session.flush()
    return appt


async def confirm_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    decided_by_user_id: UUID | None = None,
) -> Appointment:
    appt = await _apply_action(
        session, clinic_id, appointment_id, "confirm",
        decided_by_user_id=decided_by_user_id,
    )
    await get_event_bus().publish(DomainEvent(
        name="appointment.confirmed",
        payload={"id": str(appt.id), "clinic_id": str(clinic_id)},
    ))
    return appt


async def reject_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    reason: str | None = None,
    decided_by_user_id: UUID | None = None,
) -> Appointment:
    appt = await _apply_action(
        session, clinic_id, appointment_id, "reject",
        decided_by_user_id=decided_by_user_id,
        cancellation_reason=reason,
    )
    await get_event_bus().publish(DomainEvent(
        name="appointment.rejected",
        payload={"id": str(appt.id), "clinic_id": str(clinic_id)},
    ))
    return appt


async def cancel_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    reason: str | None = None,
    decided_by_user_id: UUID | None = None,
    is_patient: bool = False,
) -> Appointment:
    return await _apply_action(
        session, clinic_id, appointment_id, "cancel",
        decided_by_user_id=decided_by_user_id,
        cancellation_reason=reason,
    )


async def complete_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    decided_by_user_id: UUID | None = None,
) -> Appointment:
    return await _apply_action(
        session, clinic_id, appointment_id, "complete",
        decided_by_user_id=decided_by_user_id,
    )


async def no_show_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    decided_by_user_id: UUID | None = None,
) -> Appointment:
    return await _apply_action(
        session, clinic_id, appointment_id, "no_show",
        decided_by_user_id=decided_by_user_id,
    )


async def reschedule_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    new_starts_at: datetime,
    timezone: str,
    min_booking_notice_hours: int = 2,
    reason: str | None = None,
    decided_by_user_id: UUID | None = None,
) -> Appointment:
    original = await appointment_repo.get(session, appointment_id, clinic_id)
    if original is None:
        raise NotFoundError("Agendamento não encontrado.")

    new_appt = await create_appointment(
        session=session,
        clinic_id=clinic_id,
        patient_id=original.patient_id,
        professional_id=original.professional_id,
        specialty_id=original.specialty_id,
        starts_at=new_starts_at,
        payment_type=original.payment_type,
        timezone=timezone,
        min_booking_notice_hours=min_booking_notice_hours,
        insurance_id=original.insurance_id,
        notes=original.notes,
        source=original.source,
    )
    new_appt.rescheduled_from_id = appointment_id

    await cancel_appointment(
        session, clinic_id, appointment_id,
        reason=reason or "Remarcado",
        decided_by_user_id=decided_by_user_id,
    )
    await session.flush()
    return new_appt
