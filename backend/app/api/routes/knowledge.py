"""Rotas da base de conhecimento."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import NotFoundError
from app.models.user import User, UserRole
from app.repositories.knowledge import knowledge_repo
from app.schemas.base import APISchema
from app.schemas.knowledge import (
    KnowledgeDocumentCreate,
    KnowledgeDocumentOut,
    KnowledgeDocumentUpdate,
    KnowledgeSearchItem,
)
from app.services import audit

router = APIRouter(tags=["knowledge"])

_READERS = (UserRole.ADMIN, UserRole.ATTENDANT)
_WRITERS = (UserRole.ADMIN,)


class PaginatedKnowledge(APISchema):
    items: list[KnowledgeDocumentOut]
    total: int
    page: int
    page_size: int


@router.get("/knowledge-documents/search", response_model=list[KnowledgeSearchItem])
async def search_knowledge(
    q: str = Query(...),
    limit: int = Query(10, ge=1, le=20),
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> list[KnowledgeSearchItem]:
    if not q.strip():
        return []
    rows = await knowledge_repo.search_with_headline(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        query=q,
        limit=limit,
    )
    return [KnowledgeSearchItem.model_validate(r) for r in rows]


@router.get("/knowledge-documents", response_model=PaginatedKnowledge)
async def list_knowledge(
    category: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    include_inactive: bool = Query(False),
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> PaginatedKnowledge:
    items, total = await knowledge_repo.list_by_name(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        include_inactive=include_inactive,
        category=category,
    )
    return PaginatedKnowledge(
        items=[KnowledgeDocumentOut.model_validate(d) for d in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/knowledge-documents", response_model=KnowledgeDocumentOut, status_code=201)
async def create_knowledge(
    body: KnowledgeDocumentCreate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> KnowledgeDocumentOut:
    doc = await knowledge_repo.create(
        session,
        {
            "clinic_id": user.clinic_id,
            "title": body.title,
            "category": body.category,
            "content": body.content,
            "is_active": body.is_active,
        },
    )
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="knowledge.created",
        entity_type="knowledge_document",
        entity_id=doc.id,
        data={"title": doc.title, "category": doc.category},
    )
    return KnowledgeDocumentOut.model_validate(doc)


@router.get("/knowledge-documents/{doc_id}", response_model=KnowledgeDocumentOut)
async def get_knowledge(
    doc_id: uuid.UUID,
    user: User = require_roles(*_READERS),
    session: AsyncSession = Depends(get_db),
) -> KnowledgeDocumentOut:
    doc = await knowledge_repo.get(
        session, id=doc_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if doc is None:
        raise NotFoundError()
    return KnowledgeDocumentOut.model_validate(doc)


@router.patch("/knowledge-documents/{doc_id}", response_model=KnowledgeDocumentOut)
async def update_knowledge(
    doc_id: uuid.UUID,
    body: KnowledgeDocumentUpdate,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> KnowledgeDocumentOut:
    doc = await knowledge_repo.get(
        session, id=doc_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if doc is None:
        raise NotFoundError()

    update_data = body.model_dump(exclude_unset=True)
    for k, v in update_data.items():
        setattr(doc, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=user.clinic_id,
            actor_type="user",
            actor_user_id=user.id,
            action="knowledge.updated",
            entity_type="knowledge_document",
            entity_id=doc.id,
            data=update_data,
        )
    return KnowledgeDocumentOut.model_validate(doc)


@router.delete("/knowledge-documents/{doc_id}", status_code=204)
async def deactivate_knowledge(
    doc_id: uuid.UUID,
    user: User = require_roles(*_WRITERS),
    session: AsyncSession = Depends(get_db),
) -> None:
    doc = await knowledge_repo.deactivate(
        session, id=doc_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if doc is None:
        raise NotFoundError()
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="knowledge.deactivated",
        entity_type="knowledge_document",
        entity_id=doc_id,
        data={},
    )
