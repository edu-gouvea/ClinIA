"""Rotas de conversas para o CRM."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import NotFoundError
from app.models.conversation import Conversation
from app.models.user import User, UserRole
from app.repositories.conversation import conversation_repo
from app.repositories.message import message_repo
from app.schemas.base import APISchema

router = APIRouter(tags=["conversations"])

_STAFF = (UserRole.ADMIN, UserRole.ATTENDANT)


class ConversationOut(APISchema):
    id: uuid.UUID
    channel: str
    contact_phone: str
    contact_name: str | None
    patient_id: uuid.UUID | None
    status: str
    assigned_user_id: uuid.UUID | None
    last_message_at: str | None
    created_at: str | None


class PaginatedConversations(APISchema):
    items: list[ConversationOut]
    total: int
    page: int
    page_size: int


class MessageOut(APISchema):
    id: uuid.UUID
    direction: str
    sender_type: str
    content: str
    created_at: str | None


class PaginatedMessages(APISchema):
    items: list[MessageOut]
    total: int
    page: int
    page_size: int


def _conv_to_dict(conv: Conversation) -> dict:
    return {
        "id": conv.id,
        "channel": conv.channel,
        "contact_phone": conv.contact_phone,
        "contact_name": conv.contact_name,
        "patient_id": conv.patient_id,
        "status": conv.status,
        "assigned_user_id": conv.assigned_user_id,
        "last_message_at": conv.last_message_at.isoformat() if conv.last_message_at else None,
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
    }


@router.get("/conversations", response_model=PaginatedConversations)
async def list_conversations(
    status: str | None = Query(None),
    channel: str | None = Query(None),
    assigned_to_me: bool = Query(False),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedConversations:
    stmt = select(Conversation).where(Conversation.clinic_id == user.clinic_id)
    if status:
        stmt = stmt.where(Conversation.status == status)
    if channel:
        stmt = stmt.where(Conversation.channel == channel)
    if assigned_to_me:
        stmt = stmt.where(Conversation.assigned_user_id == user.id)
    if q:
        stmt = stmt.where(
            or_(
                Conversation.contact_name.ilike(f"%{q}%"),
                Conversation.contact_phone.ilike(f"%{q}%"),
            )
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await session.execute(count_stmt)).scalar_one()

    stmt = stmt.order_by(Conversation.last_message_at.desc().nullslast())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await session.execute(stmt)).scalars().all()

    return PaginatedConversations(
        items=[ConversationOut.model_validate(_conv_to_dict(c)) for c in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> ConversationOut:
    conv = await conversation_repo.get(session, conversation_id, user.clinic_id)
    if conv is None:
        raise NotFoundError()
    return ConversationOut.model_validate(_conv_to_dict(conv))


@router.get("/conversations/{conversation_id}/messages", response_model=PaginatedMessages)
async def list_messages(
    conversation_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedMessages:
    conv = await conversation_repo.get(session, conversation_id, user.clinic_id)
    if conv is None:
        raise NotFoundError()

    rows, total = await message_repo.list_for_conversation(
        session, conversation_id, user.clinic_id, page=page, page_size=page_size
    )
    return PaginatedMessages(
        items=[
            MessageOut.model_validate({
                "id": m.id,
                "direction": m.direction,
                "sender_type": m.sender_type,
                "content": m.content,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            })
            for m in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
