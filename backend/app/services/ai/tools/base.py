"""Base para ferramentas do agente de IA."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uuid

    from pydantic import BaseModel
    from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class ToolScope:
    clinic_id: uuid.UUID
    clinic_timezone: str
    conversation_id: uuid.UUID
    contact_phone: str
    min_booking_notice_hours: int
    booking_window_days: int
    min_cancel_notice_hours: int
    patient_id: uuid.UUID | None = None


class BaseTool(ABC):
    name: str
    description: str
    args_schema: type[BaseModel]

    @abstractmethod
    async def run(
        self, scope: ToolScope, args: BaseModel, session: AsyncSession
    ) -> dict[str, Any]:
        ...

    def to_openai_function(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.args_schema.model_json_schema(),
        }


class ToolRegistry:
    def __init__(
        self, tools: list[BaseTool], scope: ToolScope, session: AsyncSession
    ) -> None:
        self._tools = {t.name: t for t in tools}
        self._scope = scope
        self._session = session

    def to_openai_functions(self) -> list[dict[str, Any]]:
        return [t.to_openai_function() for t in self._tools.values()]

    async def execute(self, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            return {
                "ok": False,
                "error": {"code": "TOOL_NOT_FOUND", "message": f"Tool {name!r} not found."},
            }
        try:
            parsed = tool.args_schema.model_validate(raw_args)
        except Exception as exc:
            return {"ok": False, "error": {"code": "INVALID_ARGS", "message": str(exc)}}
        try:
            result = await tool.run(self._scope, parsed, self._session)
            return {"ok": True, "data": result}
        except Exception as exc:
            return {"ok": False, "error": {"code": "TOOL_ERROR", "message": str(exc)}}
