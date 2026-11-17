"""Ferramentas de agendamento (escopo seguro)."""

import uuid as _uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import AppointmentSource, AppointmentStatus
from app.repositories.appointment import appointment_repo
from app.schemas.appointment import AppointmentCreate
from app.services.ai.tools.base import BaseTool, ToolScope
from app.services.scheduling.appointment_service import (
    cancel_appointment,
    create_appointment,
    reschedule_appointment,
)


class _NoArgs(BaseModel):
    pass


class ListMyAppointmentsTool(BaseTool):
    name = "list_my_appointments"
    description = "Lista os agendamentos futuros do paciente identificado pela conversa atual."
    args_schema = _NoArgs

    async def run(self, scope: ToolScope, args: _NoArgs, session: AsyncSession) -> dict[str, Any]:
        if scope.patient_id is None:
            return {"error": {"code": "PATIENT_NOT_REGISTERED"}, "appointments": []}
        now = datetime.now(UTC)
        appts, _ = await appointment_repo.list_with_filters(
            session,
            scope.clinic_id,
            page=1,
            page_size=50,
            date_from=now,
            patient_id=scope.patient_id,
        )
        appts_data = [
            a
            for a in appts
            if a.status in (AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED)
        ]
        return {
            "appointments": [
                {
                    "id": str(a.id),
                    "starts_at": a.starts_at.isoformat(),
                    "ends_at": a.ends_at.isoformat(),
                    "status": a.status,
                    "specialty_name": a.specialty_name,
                }
                for a in appts_data
            ]
        }


class _CreateAppointmentArgs(BaseModel):
    professional_id: str
    specialty_id: str
    starts_at: datetime
    payment_type: str = "private"
    insurance_id: str | None = None


class CreateAppointmentRequestTool(BaseTool):
    name = "create_appointment_request"
    description = (
        "Cria uma solicitação de agendamento (status: pending) para o paciente da conversa. "
        "O paciente deve estar cadastrado. "
        "payment_type: 'private' ou 'insurance' (neste caso, insurance_id é obrigatório)."
    )
    args_schema = _CreateAppointmentArgs

    async def run(
        self, scope: ToolScope, args: _CreateAppointmentArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            raise ValueError(
                "PATIENT_NOT_REGISTERED: paciente não cadastrado. Use register_patient primeiro."
            )

        data = AppointmentCreate(
            patient_id=scope.patient_id,
            professional_id=_uuid.UUID(args.professional_id),
            specialty_id=_uuid.UUID(args.specialty_id),
            starts_at=args.starts_at,
            payment_type=args.payment_type,
            insurance_id=_uuid.UUID(args.insurance_id) if args.insurance_id else None,
        )
        appt = await create_appointment(
            session,
            clinic_id=scope.clinic_id,
            actor_user_id=scope.patient_id,
            source=AppointmentSource.AGENT,
            data=data,
            clinic_timezone=scope.clinic_timezone,
            min_booking_notice_hours=scope.min_booking_notice_hours,
            booking_window_days=scope.booking_window_days,
        )
        return {
            "appointment_id": str(appt.id),
            "starts_at": appt.starts_at.isoformat(),
            "ends_at": appt.ends_at.isoformat(),
            "status": appt.status,
        }


class _CancelArgs(BaseModel):
    appointment_id: str
    reason: str | None = None


class CancelMyAppointmentTool(BaseTool):
    name = "cancel_my_appointment"
    description = (
        "Cancela um agendamento do paciente da conversa. "
        "Só é possível cancelar com antecedência mínima definida pela clínica."
    )
    args_schema = _CancelArgs

    async def run(
        self, scope: ToolScope, args: _CancelArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            raise ValueError("PATIENT_NOT_REGISTERED")

        appt_id = _uuid.UUID(args.appointment_id)
        appt = await appointment_repo.get(session, appt_id, scope.clinic_id)
        if appt is None:
            raise ValueError("Agendamento não encontrado.")
        if appt.patient_id != scope.patient_id:
            raise ValueError("FORBIDDEN: este agendamento não pertence ao paciente da conversa.")

        await cancel_appointment(
            session,
            scope.clinic_id,
            appt_id,
            actor_user_id=scope.patient_id,
            reason=args.reason,
            is_patient=True,
            min_cancel_notice_hours=scope.min_cancel_notice_hours,
        )
        return {"cancelled": True, "appointment_id": args.appointment_id}


class _RescheduleArgs(BaseModel):
    appointment_id: str
    new_starts_at: datetime
    professional_id: str | None = None
    specialty_id: str | None = None


class RescheduleMyAppointmentTool(BaseTool):
    name = "reschedule_my_appointment"
    description = (
        "Remarca um agendamento do paciente da conversa para um novo horário. "
        "Cria um novo agendamento pending com rescheduled_from_id."
    )
    args_schema = _RescheduleArgs

    async def run(
        self, scope: ToolScope, args: _RescheduleArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            raise ValueError("PATIENT_NOT_REGISTERED")

        appt_id = _uuid.UUID(args.appointment_id)
        original = await appointment_repo.get(session, appt_id, scope.clinic_id)
        if original is None:
            raise ValueError("Agendamento não encontrado.")
        if original.patient_id != scope.patient_id:
            raise ValueError("FORBIDDEN: este agendamento não pertence ao paciente da conversa.")

        prof_id = (
            _uuid.UUID(args.professional_id) if args.professional_id else original.professional_id
        )
        spec_id = _uuid.UUID(args.specialty_id) if args.specialty_id else original.specialty_id

        data = AppointmentCreate(
            patient_id=scope.patient_id,
            professional_id=prof_id,
            specialty_id=spec_id,
            starts_at=args.new_starts_at,
            payment_type=original.payment_type,
            insurance_id=original.insurance_id,
        )
        new_appt = await reschedule_appointment(
            session,
            scope.clinic_id,
            appt_id,
            actor_user_id=scope.patient_id,
            data=data,
            clinic_timezone=scope.clinic_timezone,
            min_booking_notice_hours=scope.min_booking_notice_hours,
            booking_window_days=scope.booking_window_days,
        )
        return {
            "new_appointment_id": str(new_appt.id),
            "starts_at": new_appt.starts_at.isoformat(),
            "status": new_appt.status,
        }
