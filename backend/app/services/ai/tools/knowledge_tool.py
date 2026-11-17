"""Ferramenta de busca na base de conhecimento."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class SearchKnowledgeArgs(BaseModel):
    query: str


class SearchKnowledgeTool(BaseTool):
    name = "search_knowledge"
    description = "Busca informações na base de conhecimento da clínica (FAQs, políticas, etc.)."
    args_schema = SearchKnowledgeArgs

    async def run(
        self, scope: ToolScope, args: SearchKnowledgeArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.repositories.knowledge import knowledge_repo

        docs = await knowledge_repo.search(session, scope.clinic_id, args.query, limit=3)
        return {
            "results": [
                {"title": d.title, "category": d.category, "content": d.content[:500]}
                for d in docs
            ]
        }
