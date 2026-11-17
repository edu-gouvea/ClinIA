"""Ferramenta de transferência para atendente humano."""

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ai.tools.base import BaseTool, ToolScope
from app.services.conversations.handoff import request_handoff


class _TransferArgs(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


class TransferToHumanTool(BaseTool):
    name = "transfer_to_human"
    description = (
        "Transfere a conversa para um atendente humano. "
        "Use quando o paciente pedir explicitamente, ou quando a situação for complexa demais."
    )
    args_schema = _TransferArgs

    async def run(
        self, scope: ToolScope, args: _TransferArgs, session: AsyncSession
    ) -> dict[str, Any]:
        handoff = await request_handoff(
            session=session,
            clinic_id=scope.clinic_id,
            conversation_id=scope.conversation_id,
            reason=args.reason,
            requested_by="agent",
        )
        return {"handoff_id": str(handoff.id), "transferred": True}
