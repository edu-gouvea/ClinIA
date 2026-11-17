"""Repositório para KnowledgeDocument com busca full-text."""

from uuid import UUID

from sqlalchemy import func, literal, select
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
        tsquery = func.websearch_to_tsquery(literal("pt_unaccent"), query)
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

    async def search_with_headline(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        query: str,
        limit: int = 10,
    ) -> list[dict]:
        """FTS com ts_headline. Retorna lista de dicts {id, title, category, headline}."""
        tsquery = func.websearch_to_tsquery(literal("pt_unaccent"), query)
        rank = func.ts_rank(KnowledgeDocument.search_vector, tsquery)
        headline = func.ts_headline(
            literal("pt_unaccent"),
            KnowledgeDocument.content,
            tsquery,
            literal("MaxFragments=1, FragmentDelimiter=' … ', StartSel='', StopSel=''"),
        )
        stmt = (
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.title,
                KnowledgeDocument.category,
                headline.label("headline"),
            )
            .where(
                KnowledgeDocument.clinic_id == clinic_id,
                KnowledgeDocument.is_active.is_(True),
                KnowledgeDocument.search_vector.op("@@")(tsquery),
            )
            .order_by(rank.desc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).mappings().all()
        return [dict(r) for r in rows]

    async def list_by_name(
        self,
        session: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        include_inactive: bool = False,
        category: str | None = None,
    ) -> tuple[list[KnowledgeDocument], int]:
        q = select(KnowledgeDocument).where(KnowledgeDocument.clinic_id == clinic_id)
        if not include_inactive:
            q = q.where(KnowledgeDocument.is_active.is_(True))
        if category:
            q = q.where(KnowledgeDocument.category == category)
        count_q = select(func.count()).select_from(q.subquery())
        total: int = (await session.execute(count_q)).scalar_one()
        q = (
            q.order_by(KnowledgeDocument.title)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await session.execute(q)).scalars().all()
        return list(rows), total


knowledge_repo = KnowledgeDocumentRepository()
