"""Ferramenta de consulta de slots disponíveis."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

WEEKDAYS_PT = [
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
]


class GetAvailableSlotsArgs(BaseModel):
    professional_id: uuid.UUID
    date_from: date | None = None
    date_to: date | None = None


class GetAvailableSlotsTool(BaseTool):
    name = "get_available_slots"
    description = "Retorna os próximos horários disponíveis para um profissional (máx. 10)."
    args_schema = GetAvailableSlotsArgs

    async def run(
        self, scope: ToolScope, args: GetAvailableSlotsArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from app.services.scheduling.service import get_slots_for_professional

        tz = ZoneInfo(scope.clinic_timezone)
        today = datetime.now(tz).date()
        date_from = args.date_from or today
        date_to = args.date_to or (today + timedelta(days=scope.booking_window_days))

        slots = await get_slots_for_professional(
            session=session,
            clinic_id=scope.clinic_id,
            professional_id=args.professional_id,
            date_from=date_from,
            date_to=date_to,
            timezone=scope.clinic_timezone,
            min_booking_notice_hours=scope.min_booking_notice_hours,
            booking_window_days=scope.booking_window_days,
        )

        result = []
        for slot in slots[:10]:
            dt_local = slot.starts_at.astimezone(tz)
            result.append({
                "starts_at": slot.starts_at.isoformat(),
                "ends_at": slot.ends_at.isoformat(),
                "weekday": WEEKDAYS_PT[dt_local.weekday()],
                "date": dt_local.date().isoformat(),
                "time": dt_local.strftime("%H:%M"),
            })

        return {"slots": result, "total_available": len(slots)}
