"""Ferramenta de consulta de horários disponíveis."""

from __future__ import annotations

from datetime import UTC, datetime
from datetime import date as _date
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, model_validator
from sqlalchemy import select

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from app.models.professional import Professional, professional_specialties
from app.schemas.clinic import ClinicSettingsSchema
from app.services.ai.tools.base import BaseTool, ToolScope
from app.services.scheduling.service import get_slots_for_professional

WEEKDAYS_PT = [
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
]


class _GetSlotsArgs(BaseModel):
    specialty_id: str | None = None
    professional_id: str | None = None
    date_from: _date
    date_to: _date

    @model_validator(mode="after")
    def _require_one(self) -> _GetSlotsArgs:
        if self.specialty_id is None and self.professional_id is None:
            raise ValueError("Informe specialty_id ou professional_id.")
        return self


class GetAvailableSlotsTool(BaseTool):
    name = "get_available_slots"
    description = (
        "Consulta os horários disponíveis para agendamento. "
        "Informe specialty_id ou professional_id, e o período (date_from e date_to). "
        "Retorna no máximo 10 horários com o dia da semana em português."
    )
    args_schema = _GetSlotsArgs

    async def run(
        self, scope: ToolScope, args: _GetSlotsArgs, session: AsyncSession
    ) -> dict[str, Any]:
        import uuid as _uuid

        from app.models.clinic import Clinic

        clinic = await session.get(Clinic, scope.clinic_id)
        if clinic is None:
            raise ValueError("Clínica não encontrada.")
        settings = ClinicSettingsSchema.model_validate(clinic.settings or {})

        if args.professional_id:
            prof = await session.get(Professional, _uuid.UUID(args.professional_id))
            if prof is None or not prof.is_active or prof.clinic_id != scope.clinic_id:
                raise ValueError("Profissional não encontrado.")
            professionals = [prof]
        else:
            stmt = select(Professional).where(
                Professional.clinic_id == scope.clinic_id,
                Professional.is_active.is_(True),
                Professional.id.in_(
                    select(professional_specialties.c.professional_id).where(
                        professional_specialties.c.specialty_id == _uuid.UUID(
                            args.specialty_id  # type: ignore[arg-type]
                        )
                    )
                ),
            )
            result = await session.execute(stmt)
            professionals = list(result.scalars().all())

        tz = ZoneInfo(scope.clinic_timezone)
        now = datetime.now(UTC)
        all_slots: list[dict[str, Any]] = []

        for prof in professionals:
            slots = await get_slots_for_professional(
                session=session,
                clinic_id=scope.clinic_id,
                professional_id=prof.id,
                duration_minutes=prof.appointment_duration_minutes,
                timezone=scope.clinic_timezone,
                date_from=args.date_from,
                date_to=args.date_to,
                min_booking_notice_hours=settings.min_booking_notice_hours,
                booking_window_days=settings.booking_window_days,
                now=now,
            )
            for s in slots:
                local = s.starts_at.astimezone(tz)
                all_slots.append(
                    {
                        "professional_id": str(prof.id),
                        "professional_name": prof.name,
                        "starts_at": s.starts_at.isoformat(),
                        "ends_at": s.ends_at.isoformat(),
                        "weekday": WEEKDAYS_PT[local.weekday()],
                        "time_local": local.strftime("%H:%M"),
                        "date_local": local.date().isoformat(),
                    }
                )
            if len(all_slots) >= 10:
                break

        return {"slots": all_slots[:10]}
