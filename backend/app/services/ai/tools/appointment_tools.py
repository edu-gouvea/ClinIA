"""Ferramentas de agendamento para o agente."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession


class ListMyAppointmentsTool(BaseTool):
    name = "list_my_appointments"
    description = "Lista os agendamentos do paciente atual (pendentes e confirmados)."
    args_schema = type(
        "_NoArgs",
        (BaseModel,),
        {"model_config": {}, "__annotations__": {}},
    )

    async def run(
        self, scope: ToolScope, args: Any, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            return {"appointments": [], "message": "Paciente não identificado."}

        from app.repositories.appointment import appointment_repo

        appts = await appointment_repo.list_for_professional(
            session, scope.patient_id, scope.clinic_id
        )
        return {
            "appointments": [
                {
                    "id": str(a.id),
                    "specialty_name": a.specialty_name,
                    "starts_at": a.starts_at.isoformat(),
                    "status": a.status,
                }
                for a in appts
            ]
        }


class CreateAppointmentRequestArgs(BaseModel):
    professional_id: uuid.UUID
    specialty_id: uuid.UUID
    starts_at: datetime
    payment_type: str = "private"
    insurance_id: uuid.UUID | None = None
    notes: str | None = None


class CreateAppointmentRequestTool(BaseTool):
    name = "create_appointment_request"
    description = "Cria uma solicitação de agendamento para o paciente atual."
    args_schema = CreateAppointmentRequestArgs

    async def run(
        self, scope: ToolScope, args: CreateAppointmentRequestArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            return {
                "ok": False,
                "error": "Paciente não cadastrado. Use register_patient primeiro.",
            }

        from app.models.appointment import AppointmentSource
        from app.services.scheduling.appointment_service import create_appointment

        appt = await create_appointment(
            session=session,
            clinic_id=scope.clinic_id,
            patient_id=scope.patient_id,
            professional_id=args.professional_id,
            specialty_id=args.specialty_id,
            starts_at=args.starts_at,
            payment_type=args.payment_type,
            timezone=scope.clinic_timezone,
            min_booking_notice_hours=scope.min_booking_notice_hours,
            insurance_id=args.insurance_id,
            notes=args.notes,
            source=AppointmentSource.AGENT,
        )
        return {
            "appointment_id": str(appt.id),
            "starts_at": appt.starts_at.isoformat(),
            "ends_at": appt.ends_at.isoformat(),
            "status": appt.status,
        }


class CancelMyAppointmentArgs(BaseModel):
    appointment_id: uuid.UUID
    reason: str | None = None


class CancelMyAppointmentTool(BaseTool):
    name = "cancel_my_appointment"
    description = "Cancela um agendamento do paciente atual."
    args_schema = CancelMyAppointmentArgs

    async def run(
        self, scope: ToolScope, args: CancelMyAppointmentArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            return {"ok": False, "error": "Paciente não identificado."}

        from app.repositories.appointment import appointment_repo
        from app.services.scheduling.appointment_service import cancel_appointment

        appt = await appointment_repo.get(session, args.appointment_id, scope.clinic_id)
        if appt is None or appt.patient_id != scope.patient_id:
            return {
                "ok": False,
                "error": "Agendamento não encontrado ou não pertence ao paciente.",
            }

        await cancel_appointment(
            session, scope.clinic_id, args.appointment_id,
            reason=args.reason, is_patient=True
        )
        return {"ok": True, "appointment_id": str(args.appointment_id)}


class RescheduleMyAppointmentArgs(BaseModel):
    appointment_id: uuid.UUID
    new_starts_at: datetime
    reason: str | None = None


class RescheduleMyAppointmentTool(BaseTool):
    name = "reschedule_my_appointment"
    description = "Remarca um agendamento do paciente atual para um novo horário."
    args_schema = RescheduleMyAppointmentArgs

    async def run(
        self, scope: ToolScope, args: RescheduleMyAppointmentArgs, session: AsyncSession
    ) -> dict[str, Any]:
        if scope.patient_id is None:
            return {"ok": False, "error": "Paciente não identificado."}

        from app.repositories.appointment import appointment_repo
        from app.services.scheduling.appointment_service import reschedule_appointment

        appt = await appointment_repo.get(session, args.appointment_id, scope.clinic_id)
        if appt is None or appt.patient_id != scope.patient_id:
            return {
                "ok": False,
                "error": "Agendamento não encontrado ou não pertence ao paciente.",
            }

        new_appt = await reschedule_appointment(
            session, scope.clinic_id, args.appointment_id,
            new_starts_at=args.new_starts_at,
            timezone=scope.clinic_timezone,
            min_booking_notice_hours=scope.min_booking_notice_hours,
            reason=args.reason,
        )
        return {
            "new_appointment_id": str(new_appt.id),
            "starts_at": new_appt.starts_at.isoformat(),
            "status": new_appt.status,
        }
