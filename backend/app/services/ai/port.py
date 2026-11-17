"""Contrato público do agente de IA."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.services.ai.tools.base import ToolRegistry


@dataclass
class MessageContext:
    role: str  # "user" ou "assistant"
    content: str


@dataclass
class AgentContext:
    clinic_name: str
    clinic_address: str | None
    clinic_phone: str | None
    clinic_timezone: str
    now_local: datetime  # datetime com tzinfo no fuso da clínica
    conversation_id: uuid.UUID
    contact_phone: str
    contact_name: str | None
    patient_summary: str | None  # resumo em texto ou None se não cadastrado
    last_messages: list[MessageContext]  # últimas 20 mensagens


@dataclass
class ToolCallRecord:
    name: str
    args: dict[str, Any]
    result_summary: str
    duration_ms: int


@dataclass
class AgentReply:
    text: str
    handoff_requested: bool = False
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


class AgentPort(Protocol):
    async def respond(
        self, context: AgentContext, tools: ToolRegistry
    ) -> AgentReply: ...
