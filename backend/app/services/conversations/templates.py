"""Templates de mensagens automáticas para notificações ao paciente."""

from datetime import datetime
from zoneinfo import ZoneInfo


def _fmt_dt(dt: datetime, tz: str) -> str:
    local = dt.astimezone(ZoneInfo(tz))
    return local.strftime("%d/%m às %H:%M")


def appointment_confirmed(
    *,
    professional_name: str,
    starts_at: datetime,
    clinic_timezone: str,
    clinic_address: str | None,
) -> str:
    dt_str = _fmt_dt(starts_at, clinic_timezone)
    base = f"✅ Consulta confirmada com {professional_name} em {dt_str}."
    if clinic_address:
        base += f" Local: {clinic_address}."
    return base


def appointment_rejected(
    *,
    professional_name: str,
    starts_at: datetime,
    clinic_timezone: str,
) -> str:
    dt_str = _fmt_dt(starts_at, clinic_timezone)
    return (
        f"❌ Infelizmente sua consulta com {professional_name} em {dt_str} "
        f"não pôde ser confirmada. Entre em contato para remarcar."
    )


def appointment_cancelled_by_clinic(
    *,
    professional_name: str,
    starts_at: datetime,
    clinic_timezone: str,
    clinic_address: str | None,
) -> str:
    dt_str = _fmt_dt(starts_at, clinic_timezone)
    return (
        f"⚠️ Sua consulta com {professional_name} em {dt_str} foi cancelada pela clínica. "
        f"Entre em contato para reagendar."
    )


def release_to_bot() -> str:
    return "👋 O atendimento humano foi encerrado. Estou aqui para continuar te ajudando!"
