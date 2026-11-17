"""Ferramenta de transferência para atendente humano."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class TransferToHumanArgs(BaseModel):
    reason: str | None = None


class TransferToHumanTool(BaseTool):
    name = "transfer_to_human"
    description = "Transfere o atendimento para um atendente humano quando necessário."
    args_schema = TransferToHumanArgs

    async def run(
        self, scope: ToolScope, args: TransferToHumanArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.services.conversations.handoff import request_handoff

        handoff = await request_handoff(
            session,
            clinic_id=scope.clinic_id,
            conversation_id=scope.conversation_id,
            reason=args.reason,
            requested_by="agent",
        )
        return {"handoff_id": str(handoff.id), "status": "waiting_human"}
