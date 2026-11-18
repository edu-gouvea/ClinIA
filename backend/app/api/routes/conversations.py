"""Rotas de conversas para o CRM."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import NotFoundError
from app.models.conversation import Conversation, HumanHandoff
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


# ── Ações do atendente ────────────────────────────────────────────────────────


class AssignBody(APISchema):
    user_id: uuid.UUID | None = None


class SendMessageBody(APISchema):
    content: str = Field(..., min_length=1, max_length=4096)


class HandoffOut(APISchema):
    id: uuid.UUID
    conversation_id: uuid.UUID
    reason: str | None
    requested_by: str
    requested_at: str
    accepted_by_user_id: uuid.UUID | None
    accepted_at: str | None
    wait_seconds: int | None


class PaginatedHandoffs(APISchema):
    items: list[HandoffOut]
    total: int
    page: int
    page_size: int


@router.post("/conversations/{conversation_id}/assign", status_code=204)
async def assign_conversation(
    conversation_id: uuid.UUID,
    body: AssignBody,
    request: Request,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    from app.services.conversations.service import assign_conversation as svc_assign

    assign_to = body.user_id or user.id
    await svc_assign(
        session,
        conversation_id=conversation_id,
        clinic_id=user.clinic_id,
        assign_to_user_id=assign_to,
        actor_user_id=user.id,
        actor_role=user.role,
        hub=request.app.state.hub,
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    status_code=201,
    response_model=MessageOut,
)
async def send_attendant_message(
    conversation_id: uuid.UUID,
    body: SendMessageBody,
    request: Request,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> MessageOut:
    from app.services.channels.base import get_channel
    from app.services.conversations.service import send_attendant_message as svc_send

    conv = await conversation_repo.get(session, conversation_id, user.clinic_id)
    if conv is None:
        raise NotFoundError()

    channel = get_channel(conv.channel) or request.app.state.simulator_channel

    msg = await svc_send(
        session,
        conversation_id=conversation_id,
        clinic_id=user.clinic_id,
        actor_user_id=user.id,
        actor_role=user.role,
        text=body.content,
        hub=request.app.state.hub,
        channel_adapter=channel,
    )
    return MessageOut.model_validate({
        "id": msg.id,
        "direction": msg.direction,
        "sender_type": msg.sender_type,
        "content": msg.content,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    })


@router.post("/conversations/{conversation_id}/release", status_code=204)
async def release_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    from app.services.channels.base import get_channel
    from app.services.conversations.service import release_conversation as svc_release

    conv = await conversation_repo.get(session, conversation_id, user.clinic_id)
    if conv is None:
        raise NotFoundError()

    channel = get_channel(conv.channel) or request.app.state.simulator_channel
    await svc_release(
        session,
        conversation_id=conversation_id,
        clinic_id=user.clinic_id,
        actor_user_id=user.id,
        hub=request.app.state.hub,
        channel_adapter=channel,
    )


@router.post("/conversations/{conversation_id}/close", status_code=204)
async def close_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    from app.services.conversations.service import close_conversation as svc_close

    await svc_close(
        session,
        conversation_id=conversation_id,
        clinic_id=user.clinic_id,
        actor_user_id=user.id,
        hub=request.app.state.hub,
    )


@router.get("/handoffs", response_model=PaginatedHandoffs)
async def list_handoffs(
    status: str | None = Query(None, description="open|resolved"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedHandoffs:
    stmt = select(HumanHandoff).where(HumanHandoff.clinic_id == user.clinic_id)
    if status == "open":
        stmt = stmt.where(HumanHandoff.resolved_at.is_(None))
    elif status == "resolved":
        stmt = stmt.where(HumanHandoff.resolved_at.isnot(None))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await session.execute(count_stmt)).scalar_one()

    stmt = stmt.order_by(HumanHandoff.requested_at.desc())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await session.execute(stmt)).scalars().all()

    now = datetime.now(UTC)

    def _to_out(h: HumanHandoff) -> dict:
        wait = None
        if h.accepted_at is None and h.resolved_at is None:
            wait = int((now - h.requested_at).total_seconds())
        return {
            "id": h.id,
            "conversation_id": h.conversation_id,
            "reason": h.reason,
            "requested_by": h.requested_by,
            "requested_at": h.requested_at.isoformat(),
            "accepted_by_user_id": h.accepted_by_user_id,
            "accepted_at": h.accepted_at.isoformat() if h.accepted_at else None,
            "wait_seconds": wait,
        }

    return PaginatedHandoffs(
        items=[HandoffOut.model_validate(_to_out(h)) for h in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
