"""Repositório para KnowledgeDocument com busca full-text."""

from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeDocument
from app.repositories.base import BaseRepository


class KnowledgeDocumentRepository(BaseRepository[KnowledgeDocument]):
    model = KnowledgeDocument

    async def search(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        query: str,
        category: str | None = None,
        limit: int = 3,
    ) -> list[KnowledgeDocument]:
        """Busca full-text usando configuração pt_unaccent."""
        tsquery = func.websearch_to_tsquery(text("'pt_unaccent'"), query)
        rank = func.ts_rank(KnowledgeDocument.search_vector, tsquery)

        q = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.clinic_id == clinic_id,
                KnowledgeDocument.is_active.is_(True),
                KnowledgeDocument.search_vector.op("@@")(tsquery),
            )
            .order_by(rank.desc())
            .limit(limit)
        )
        if category:
            q = q.where(KnowledgeDocument.category == category)

        result = await session.execute(q)
        return list(result.scalars().all())


knowledge_repo = KnowledgeDocumentRepository()
