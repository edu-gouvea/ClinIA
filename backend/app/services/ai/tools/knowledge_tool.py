"""Ferramenta de busca na base de conhecimento."""

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.knowledge import knowledge_repo
from app.services.ai.tools.base import BaseTool, ToolScope


class _SearchKnowledgeArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)


class SearchKnowledgeTool(BaseTool):
    name = "search_knowledge"
    description = (
        "Busca informações na base de conhecimento da clínica. "
        "Retorna até 3 trechos relevantes. Use para responder dúvidas sobre procedimentos, "
        "políticas, preparo para exames etc."
    )
    args_schema = _SearchKnowledgeArgs

    async def run(
        self, scope: ToolScope, args: _SearchKnowledgeArgs, session: AsyncSession
    ) -> dict[str, Any]:
        docs = await knowledge_repo.search(session, scope.clinic_id, args.query, limit=3)
        return {
            "results": [
                {"title": d.title, "category": d.category, "content": d.content[:500]}
                for d in docs
            ]
        }
