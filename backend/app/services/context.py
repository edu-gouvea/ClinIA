"""Contexto de uma operação de domínio: clínica, quem age, relógio e a transação."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.core.errors import ForbiddenError
from app.models import AuditEvent, Clinic, User

if TYPE_CHECKING:
    import uuid

# Mesma tabela de src/lib/permissions.ts: a interface só esconde o que aqui falharia.
PERMISSIONS: dict[str, set[str]] = {
    "admin": {"reports.view", "team.manage", "clinic.manage"},
    "attendant": set(),
}


@dataclass
class ClinicContext:
    """``actor`` é ``None`` quando quem age é o agente de IA ou o canal (WhatsApp)."""

    session: AsyncSession
    clinic: Clinic
    actor: User | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: Tópicos alterados; publicados no tempo real depois do commit.
    changed: set[str] = field(default_factory=set)
    #: Efeitos a executar depois do commit (ex.: enviar pelo WhatsApp).
    after_commit: list[Any] = field(default_factory=list)
    _ticks: int = 0

    @property
    def clinic_id(self) -> uuid.UUID:
        return self.clinic.id

    @property
    def actor_id(self) -> uuid.UUID | None:
        return self.actor.id if self.actor else None

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.clinic.timezone)

    @property
    def today(self) -> date:
        return self.now.astimezone(self.tz).date()

    def tick(self) -> datetime:
        """Instante único e crescente dentro da operação: mantém a ordem das mensagens gravadas juntas."""
        self._ticks += 1
        return self.now + timedelta(microseconds=self._ticks)

    def require(self, permission: str) -> None:
        if self.actor is None or permission not in PERMISSIONS.get(self.actor.role, set()):
            raise ForbiddenError("Seu perfil não permite esta alteração. Peça a um administrador da clínica.")

    # ── datas: a API fala em data/hora de parede da clínica; o banco guarda UTC ──
    def to_utc(self, day: date, minute: int) -> datetime:
        local = datetime.combine(day, time(0), self.tz) + timedelta(minutes=minute)
        return local.astimezone(UTC)

    def local(self, moment: datetime) -> datetime:
        return moment.astimezone(self.tz)

    def audit(self, event_type: str, entity_type: str, entity_id: uuid.UUID, description: str, **details: Any) -> None:
        """Auditoria na mesma transação da alteração. Nunca recebe texto de mensagem."""
        self.session.add(
            AuditEvent(
                clinic_id=self.clinic_id,
                actor_id=self.actor_id,
                created_at=self.now,
                event_type=event_type,
                entity_type=entity_type,
                entity_id=entity_id,
                details={"description": description, **details},
            )
        )
        self.changed.add(entity_type)


def parse_time(value: str) -> int:
    """``HH:MM`` → minutos desde 00:00."""
    return int(value[:2]) * 60 + int(value[3:5])


def format_time(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def minute_of(moment: time) -> int:
    return moment.hour * 60 + moment.minute


def js_weekday(day: date) -> int:
    """0 = domingo … 6 = sábado (convenção do CRM e de ``weekday`` no banco)."""
    return (day.weekday() + 1) % 7


def national_phone(value: str) -> str:
    """Dígitos do telefone brasileiro sem o código do país."""
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[2:] if len(digits) > 11 and digits.startswith("55") else digits


def display_phone(digits: str) -> str:
    if len(digits) == 11:
        return f"({digits[:2]}) {digits[2:7]}-{digits[7:]}"
    if len(digits) == 10:
        return f"({digits[:2]}) {digits[2:6]}-{digits[6:]}"
    return digits
