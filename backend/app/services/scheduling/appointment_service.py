"""Service de agendamentos: validação, criação e transições de estado."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.events import DomainEvent, get_event_bus
from app.models.appointment import Appointment, AppointmentStatus, PaymentType
from app.models.insurance import Insurance
from app.models.patient import Patient
from app.models.professional import Professional, professional_specialties
from app.models.specialty import Specialty
from app.repositories.appointment import appointment_repo
from app.schemas.appointment import AppointmentCreate
from app.services import audit
from app.services.scheduling.appointment_states import InvalidTransitionError, apply_transition
from app.services.scheduling.service import is_slot_available


def _transition(appt: Appointment, action: str) -> str:
    try:
        return apply_transition(appt.status, action)
    except InvalidTransitionError as e:
        raise ConflictError(
            f"Transição inválida: {e.current!r} não pode receber ação {e.action!r}.",
            details={"code": "INVALID_STATUS_TRANSITION", "current": e.current, "action": e.action},
        ) from e


async def _get_or_404(session: AsyncSession, appointment_id: UUID, clinic_id: UUID) -> Appointment:
    appt = await appointment_repo.get(session, appointment_id, clinic_id)
    if appt is None:
        raise NotFoundError("Agendamento não encontrado.")
    return appt


async def create_appointment(
    session: AsyncSession,
    *,
    clinic_id: UUID,
    actor_user_id: UUID,
    source: str,
    data: AppointmentCreate,
    clinic_timezone: str,
    min_booking_notice_hours: int,
    booking_window_days: int,
    rescheduled_from_id: UUID | None = None,
) -> Appointment:
    """Cria agendamento com todas as validações."""
    prof_result = await session.execute(
        select(Professional).where(
            Professional.id == data.professional_id,
            Professional.clinic_id == clinic_id,
            Professional.is_active.is_(True),
        )
    )
    professional = prof_result.scalar_one_or_none()
    if professional is None:
        raise NotFoundError("Profissional não encontrado ou inativo.")

    spec_result = await session.execute(
        select(Specialty).where(
            Specialty.id == data.specialty_id,
            Specialty.clinic_id == clinic_id,
            Specialty.is_active.is_(True),
        )
    )
    specialty = spec_result.scalar_one_or_none()
    if specialty is None:
        raise NotFoundError("Especialidade não encontrada ou inativa.")

    link = await session.execute(
        select(professional_specialties).where(
            professional_specialties.c.professional_id == data.professional_id,
            professional_specialties.c.specialty_id == data.specialty_id,
        )
    )
    if link.first() is None:
        raise BusinessRuleError("Especialidade não vinculada ao profissional.")

    patient_result = await session.execute(
        select(Patient).where(
            Patient.id == data.patient_id,
            Patient.clinic_id == clinic_id,
        )
    )
    patient = patient_result.scalar_one_or_none()
    if patient is None:
        raise NotFoundError("Paciente não encontrado.")

    if data.payment_type == PaymentType.INSURANCE:
        if data.insurance_id is None:
            raise BusinessRuleError("insurance_id obrigatório quando payment_type=insurance.")
        ins_result = await session.execute(
            select(Insurance).where(
                Insurance.id == data.insurance_id,
                Insurance.clinic_id == clinic_id,
                Insurance.is_active.is_(True),
            )
        )
        if ins_result.scalar_one_or_none() is None:
            raise NotFoundError("Convênio não encontrado ou inativo.")

    starts_at_utc = data.starts_at
    if starts_at_utc.tzinfo is None:
        starts_at_utc = starts_at_utc.replace(tzinfo=UTC)

    available = await is_slot_available(
        session,
        clinic_id,
        data.professional_id,
        starts_at_utc,
        professional.appointment_duration_minutes,
        clinic_timezone,
        min_booking_notice_hours,
        booking_window_days,
    )
    if not available:
        raise BusinessRuleError(
            "Horário não disponível.",
            details={"code": "SLOT_UNAVAILABLE"},
        )

    ends_at_utc = starts_at_utc + timedelta(minutes=professional.appointment_duration_minutes)

    appt_data = {
        "clinic_id": clinic_id,
        "patient_id": data.patient_id,
        "professional_id": data.professional_id,
        "specialty_id": data.specialty_id,
        "specialty_name": specialty.name,
        "starts_at": starts_at_utc,
        "ends_at": ends_at_utc,
        "status": AppointmentStatus.PENDING,
        "payment_type": data.payment_type,
        "insurance_id": data.insurance_id,
        "source": source,
        "notes": data.notes,
        "rescheduled_from_id": rescheduled_from_id,
    }
    try:
        appt = await appointment_repo.create(session, appt_data)
    except IntegrityError:
        await session.rollback()
        raise ConflictError(
            "Horário já ocupado.",
            details={"code": "SLOT_UNAVAILABLE"},
        ) from None

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.created",
        entity_type="appointment",
        entity_id=appt.id,
        data={
            "professional_id": str(data.professional_id),
            "starts_at": starts_at_utc.isoformat(),
        },
    )
    await get_event_bus().publish(
        DomainEvent(
            name="appointment.created",
            payload={
                "id": str(appt.id),
                "clinic_id": str(clinic_id),
                "patient_id": str(data.patient_id),
                "patient_name": patient.name,
                "professional_id": str(data.professional_id),
                "professional_name": professional.name,
                "starts_at": starts_at_utc.isoformat(),
                "ends_at": ends_at_utc.isoformat(),
                "status": AppointmentStatus.PENDING,
            },
        )
    )
    return appt


async def confirm_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
) -> Appointment:
    appt = await _get_or_404(session, appointment_id, clinic_id)
    new_status = _transition(appt, "confirm")

    appt.status = new_status
    appt.decided_by_user_id = actor_user_id
    appt.decided_at = datetime.now(UTC)
    await session.flush()

    if appt.rescheduled_from_id:
        original = await appointment_repo.get(session, appt.rescheduled_from_id, clinic_id)
        if original and original.status in (AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED):
            original.status = AppointmentStatus.CANCELLED
            original.cancellation_reason = "remarcado"
            await session.flush()
            await get_event_bus().publish(
                DomainEvent(
                    name="appointment.cancelled",
                    payload={
                        "id": str(original.id),
                        "clinic_id": str(clinic_id),
                        "reason": "remarcado",
                    },
                )
            )

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.confirmed",
        entity_type="appointment",
        entity_id=appointment_id,
        data={},
    )
    await get_event_bus().publish(
        DomainEvent(
            name="appointment.confirmed",
            payload={
                "id": str(appt.id),
                "clinic_id": str(clinic_id),
                "decided_by_user_id": str(actor_user_id),
                "decided_at": appt.decided_at.isoformat() if appt.decided_at else None,
            },
        )
    )
    return appt


async def reject_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
    reason: str | None = None,
) -> Appointment:
    appt = await _get_or_404(session, appointment_id, clinic_id)
    new_status = _transition(appt, "reject")

    appt.status = new_status
    appt.decided_by_user_id = actor_user_id
    appt.decided_at = datetime.now(UTC)
    if reason:
        appt.cancellation_reason = reason
    await session.flush()

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.rejected",
        entity_type="appointment",
        entity_id=appointment_id,
        data={"reason": reason},
    )
    await get_event_bus().publish(
        DomainEvent(
            name="appointment.rejected",
            payload={
                "id": str(appt.id),
                "clinic_id": str(clinic_id),
                "reason": reason,
            },
        )
    )
    return appt


async def cancel_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
    reason: str | None = None,
    is_patient: bool = False,
    min_cancel_notice_hours: int = 24,
) -> Appointment:
    appt = await _get_or_404(session, appointment_id, clinic_id)

    if is_patient:
        starts_at_utc = appt.starts_at
        if starts_at_utc.tzinfo is None:
            starts_at_utc = starts_at_utc.replace(tzinfo=UTC)
        deadline = starts_at_utc - timedelta(hours=min_cancel_notice_hours)
        if datetime.now(UTC) > deadline:
            raise BusinessRuleError(
                f"Cancelamento pelo paciente não permitido com menos de "
                f"{min_cancel_notice_hours}h de antecedência."
            )

    new_status = _transition(appt, "cancel")
    appt.status = new_status
    if reason:
        appt.cancellation_reason = reason
    await session.flush()

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.cancelled",
        entity_type="appointment",
        entity_id=appointment_id,
        data={"reason": reason, "is_patient": is_patient},
    )
    await get_event_bus().publish(
        DomainEvent(
            name="appointment.cancelled",
            payload={
                "id": str(appt.id),
                "clinic_id": str(clinic_id),
                "reason": reason,
            },
        )
    )
    return appt


async def complete_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
    notes: str | None = None,
) -> Appointment:
    appt = await _get_or_404(session, appointment_id, clinic_id)

    starts_at_utc = appt.starts_at
    if starts_at_utc.tzinfo is None:
        starts_at_utc = starts_at_utc.replace(tzinfo=UTC)
    if datetime.now(UTC) < starts_at_utc:
        raise BusinessRuleError("Agendamento ainda não ocorreu.")

    new_status = _transition(appt, "complete")
    appt.status = new_status
    if notes:
        appt.notes = notes
    await session.flush()

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.completed",
        entity_type="appointment",
        entity_id=appointment_id,
        data={},
    )
    return appt


async def no_show_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
) -> Appointment:
    appt = await _get_or_404(session, appointment_id, clinic_id)

    starts_at_utc = appt.starts_at
    if starts_at_utc.tzinfo is None:
        starts_at_utc = starts_at_utc.replace(tzinfo=UTC)
    if datetime.now(UTC) < starts_at_utc:
        raise BusinessRuleError("Agendamento ainda não ocorreu.")

    new_status = _transition(appt, "no_show")
    appt.status = new_status
    await session.flush()

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=actor_user_id,
        action="appointment.no_show",
        entity_type="appointment",
        entity_id=appointment_id,
        data={},
    )
    return appt


async def reschedule_appointment(
    session: AsyncSession,
    clinic_id: UUID,
    original_id: UUID,
    actor_user_id: UUID,
    data: AppointmentCreate,
    clinic_timezone: str,
    min_booking_notice_hours: int,
    booking_window_days: int,
) -> Appointment:
    original = await _get_or_404(session, original_id, clinic_id)

    if original.status not in (AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED):
        raise BusinessRuleError(
            "Apenas agendamentos pending ou confirmed podem ser remarcados."
        )

    existing_reschedule = await appointment_repo.get_pending_reschedule(
        session, original_id, clinic_id
    )
    if existing_reschedule is not None:
        raise ConflictError(
            "Já existe uma remarcação pendente para este agendamento.",
            details={"code": "RESCHEDULE_ALREADY_PENDING"},
        )

    new_appt = await create_appointment(
        session,
        clinic_id=clinic_id,
        actor_user_id=actor_user_id,
        source=original.source,
        data=data,
        clinic_timezone=clinic_timezone,
        min_booking_notice_hours=min_booking_notice_hours,
        booking_window_days=booking_window_days,
        rescheduled_from_id=original_id,
    )

    await get_event_bus().publish(
        DomainEvent(
            name="appointment.rescheduled",
            payload={
                "new_id": str(new_appt.id),
                "original_id": str(original_id),
                "clinic_id": str(clinic_id),
            },
        )
    )
    return new_appt
