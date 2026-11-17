"""Base para ferramentas e ToolRegistry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from app.core.logging import get_logger

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)


@dataclass
class ToolScope:
    """Dados de escopo injetados pelo backend — nunca vêm dos argumentos do modelo."""

    clinic_id: uuid.UUID
    clinic_timezone: str
    conversation_id: uuid.UUID
    contact_phone: str
    min_booking_notice_hours: int
    booking_window_days: int
    min_cancel_notice_hours: int
    patient_id: uuid.UUID | None = None  # mutável: register_patient pode atualizar


class BaseTool(ABC):
    name: str
    description: str
    args_schema: type[BaseModel]

    @abstractmethod
    async def run(
        self, scope: ToolScope, args: BaseModel, session: AsyncSession
    ) -> dict[str, Any]:
        """Executa a ferramenta. Pode lançar qualquer exceção — o registry captura."""

    def to_openai_function(self) -> dict[str, Any]:
        """Converte para o formato function-calling da OpenAI."""
        schema = self.args_schema.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


class ToolRegistry:
    def __init__(
        self,
        tools: list[BaseTool],
        scope: ToolScope,
        session: AsyncSession,
    ) -> None:
        self._tools: dict[str, BaseTool] = {t.name: t for t in tools}
        self._scope = scope
        self._session = session

    @property
    def scope(self) -> ToolScope:
        return self._scope

    def to_openai_functions(self) -> list[dict[str, Any]]:
        return [t.to_openai_function() for t in self._tools.values()]

    async def execute(self, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            return {
                "ok": False,
                "error": {
                    "code": "TOOL_NOT_FOUND",
                    "message": f"Ferramenta '{name}' não encontrada.",
                },
            }
        try:
            args = tool.args_schema.model_validate(raw_args)
        except ValidationError as exc:
            return {
                "ok": False,
                "error": {"code": "INVALID_ARGS", "message": str(exc)},
            }
        try:
            result = await tool.run(self._scope, args, self._session)
            return {"ok": True, "data": result}
        except Exception as exc:
            logger.error("tool_error", tool_name=name, exc_info=exc)
            return {
                "ok": False,
                "error": {"code": "TOOL_ERROR", "message": str(exc)},
            }
