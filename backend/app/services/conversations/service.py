"""Conversas: mesmas regras de ``src/lib/services.ts`` (conversation.*).

Estados: ``ia`` → ``aguardando`` (encaminhada) → ``humano`` (assumida) → ``ia`` (devolvida) ou
``encerrada``. Uma mensagem do paciente depois do encerramento abre nova sessão.
O texto das mensagens nunca vai para logs nem para a auditoria.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from app.core.errors import ConflictError, ForbiddenError, InvalidStateError, NotFoundError, ValidationError
from app.models import Conversation, ConversationSession, HumanHandoff, Message, Patient
from app.repositories import conversations as repo

if TYPE_CHECKING:
    from app.services.context import ClinicContext

MAX_TEXT = 5000


async def _load(ctx: ClinicContext, conversation_id: uuid.UUID) -> tuple[Conversation, ConversationSession]:
    conversation = await repo.get_conversation(ctx.session, ctx.clinic_id, conversation_id, lock=True)
    if not conversation:
        raise NotFoundError("Conversa não encontrada.")
    session = await repo.current_session(ctx.session, ctx.clinic_id, conversation.id)
    return conversation, session


def _own(ctx: ClinicContext, conversation: Conversation) -> None:
    if conversation.status == "humano" and conversation.assignee_id == ctx.actor_id:
        return
    if conversation.assignee_id:
        raise ForbiddenError("Esta conversa está com outro atendente. Você pode acompanhar o histórico.")
    raise InvalidStateError("Assuma a conversa antes de responder ou alterar o atendimento.")


def _message(ctx: ClinicContext, session_id: uuid.UUID, author: str, body: str, **values) -> Message:
    message = Message(
        clinic_id=ctx.clinic_id,
        id=uuid.uuid4(),
        created_at=ctx.now,
        session_id=session_id,
        author=author,
        body=body,
        **values,
    )
    message.idempotency_key = values.get("idempotency_key") or str(message.id)
    ctx.session.add(message)
    ctx.changed.add("conversation")
    return message


def _event(ctx: ClinicContext, conversation: Conversation, session: ConversationSession, kind: str, text: str) -> None:
    """Evento administrativo: auditoria + linha de evento no histórico da conversa."""
    ctx.audit(kind, "conversation", conversation.id, text, sessionId=str(session.id))
    _message(ctx, session.id, "evento", text, delivery="enviada", user_id=ctx.actor_id)


async def _open_handoff(ctx: ClinicContext, session_id: uuid.UUID) -> HumanHandoff | None:
    handoffs = await repo.list_handoffs(ctx.session, ctx.clinic_id, session_id)
    return next((h for h in reversed(handoffs) if h.resolved_at is None), None)


async def _request_handoff(ctx: ClinicContext, conversation: Conversation, session, reason: str) -> None:
    conversation.status, conversation.assignee_id = "aguardando", None
    ctx.session.add(
        HumanHandoff(
            clinic_id=ctx.clinic_id, created_at=ctx.now, session_id=session.id, reason=reason, requested_at=ctx.now
        )
    )
    _event(ctx, conversation, session, "conversation.request", f"Encaminhamento: {reason}.")


# ── recepção ─────────────────────────────────────────────────────────────────


async def claim(ctx: ClinicContext, conversation_id: uuid.UUID) -> Conversation:
    conversation, session = await _load(ctx, conversation_id)
    if conversation.status == "encerrada":
        raise InvalidStateError("O atendimento foi encerrado. Uma nova mensagem do paciente inicia outra sessão.")
    if conversation.assignee_id == ctx.actor_id:
        return conversation
    if conversation.assignee_id is not None:
        raise ForbiddenError("Outro atendente é responsável por esta conversa. Você pode acompanhar o histórico.")
    conversation.status, conversation.assignee_id = "humano", ctx.actor_id
    handoff = await _open_handoff(ctx, session.id)
    if handoff:
        handoff.claimed_at, handoff.assignee_id = ctx.now, ctx.actor_id
    else:
        ctx.session.add(
            HumanHandoff(
                clinic_id=ctx.clinic_id,
                created_at=ctx.now,
                session_id=session.id,
                reason="Assumida pela recepção",
                requested_at=ctx.now,
                claimed_at=ctx.now,
                assignee_id=ctx.actor_id,
            )
        )
    _event(ctx, conversation, session, "conversation.claim", f"{ctx.actor.name} assumiu a conversa.")
    await ctx.session.flush()
    return conversation


async def _finish(ctx: ClinicContext, conversation_id: uuid.UUID, close: bool) -> Conversation:
    conversation, session = await _load(ctx, conversation_id)
    _own(ctx, conversation)
    if close:
        _event(
            ctx,
            conversation,
            session,
            "conversation.close",
            "Atendimento encerrado. Uma nova mensagem iniciará outra sessão, preservando este histórico.",
        )
        session.closed_at = ctx.now
    else:
        _event(
            ctx,
            conversation,
            session,
            "conversation.return",
            "Conversa devolvida à IA. Ela retomará após a próxima mensagem do paciente.",
        )
    handoff = await _open_handoff(ctx, session.id)
    if handoff:
        handoff.resolved_at = ctx.now
    # A ordem importa para o CHECK (humano ⇔ responsável): os dois campos mudam no mesmo UPDATE.
    conversation.status, conversation.assignee_id = ("encerrada" if close else "ia"), None
    await ctx.session.flush()
    return conversation


async def give_back(ctx: ClinicContext, conversation_id: uuid.UUID) -> Conversation:
    return await _finish(ctx, conversation_id, close=False)


async def close(ctx: ClinicContext, conversation_id: uuid.UUID) -> Conversation:
    return await _finish(ctx, conversation_id, close=True)


async def send(ctx: ClinicContext, conversation_id: uuid.UUID, text: str, message_id: str) -> tuple[Message, bool]:
    """Mensagem do atendente, idempotente por ``message_id``.

    Devolve ``(mensagem, enviar)``: ``enviar`` é falso quando a repetição não exige novo envio.
    A entrega pelo canal acontece depois do commit (ver ``after_commit``).
    """
    conversation, session = await _load(ctx, conversation_id)
    _own(ctx, conversation)
    if not text.strip():
        raise ValidationError("Digite uma mensagem para enviar.", "text")
    if len(text) > MAX_TEXT:
        raise ValidationError("Use até 5.000 caracteres por mensagem.", "text")
    if not message_id.strip():
        raise ValidationError("A mensagem precisa de um identificador para evitar duplicação.", "messageId")
    existing = await repo.message_by_key(ctx.session, ctx.clinic_id, message_id, lock=True)
    if existing:
        same = existing.author == "humano" and existing.user_id == ctx.actor_id and existing.session_id == session.id
        if not same:
            raise ConflictError("Não é possível reenviar esta mensagem em outra sessão ou autoria.")
        if existing.delivery != "falha":
            return existing, False
        existing.delivery, existing.attempts, existing.created_at = "pendente", existing.attempts + 1, ctx.now
        ctx.changed.add("conversation")
        await ctx.session.flush()
        return existing, True
    message = _message(
        ctx, session.id, "humano", text.strip(), user_id=ctx.actor_id, idempotency_key=message_id, attempts=1
    )
    await ctx.session.flush()
    return message, True


async def record_delivery(ctx: ClinicContext, message: Message, delivery: str, external_id: str | None = None) -> None:
    """Relatório do canal: só uma mensagem pendente muda (relatórios podem chegar repetidos ou tarde)."""
    if external_id and not message.external_id:
        message.external_id = external_id
    if message.delivery != "pendente" and not (message.delivery == "enviada" and delivery == "falha"):
        await ctx.session.flush()
        return
    if message.delivery == "pendente" and delivery == "enviada" and message.author == "humano":
        session = await ctx.session.get(ConversationSession, message.session_id)
        retried = message.attempts > 1
        ctx.session.add_all([])
        ctx.audit(
            "conversation.send",
            "conversation",
            session.conversation_id,
            "Mensagem humana enviada após nova tentativa." if retried else "Mensagem humana enviada.",
            sessionId=str(session.id),
            authorId=str(message.user_id),
        )
    message.delivery = delivery
    ctx.changed.add("conversation")
    await ctx.session.flush()


# ── paciente (canal) e agente de IA ──────────────────────────────────────────


async def receive(
    ctx: ClinicContext,
    patient: Patient,
    text: str,
    *,
    channel: str,
    contact_phone: str,
    external_id: str | None = None,
) -> tuple[Conversation, ConversationSession, Message]:
    """Mensagem recebida do paciente: cria a conversa ou reabre em nova sessão se estava encerrada."""
    if not text.strip():
        raise ValidationError("Mensagem vazia.", "text")
    conversation = await repo.conversation_for_patient(ctx.session, ctx.clinic_id, patient.id, lock=True)
    session = None
    if conversation is None:
        conversation = Conversation(
            clinic_id=ctx.clinic_id, id=uuid.uuid4(), created_at=ctx.now, patient_id=patient.id, status="ia"
        )
        ctx.session.add(conversation)
        await ctx.session.flush()
    else:
        session = await repo.current_session(ctx.session, ctx.clinic_id, conversation.id)
    conversation.channel, conversation.contact_phone = channel, contact_phone
    reopened = conversation.status == "encerrada"
    if session is None or session.closed_at is not None or reopened:
        if session is not None and session.closed_at is None:
            session.closed_at = ctx.now
            await ctx.session.flush()
        session = ConversationSession(
            clinic_id=ctx.clinic_id, id=uuid.uuid4(), created_at=ctx.now, conversation_id=conversation.id,
            opened_at=ctx.now,
        )  # fmt: skip
        ctx.session.add(session)
        conversation.status, conversation.assignee_id = "ia", None
        await ctx.session.flush()
        if reopened:
            _event(
                ctx,
                conversation,
                session,
                "conversation.reopen",
                "Nova sessão iniciada por uma mensagem do paciente. O histórico anterior permanece disponível.",
            )
    key = f"{channel}:{external_id}" if external_id else None
    message = _message(
        ctx, session.id, "paciente", text.strip()[:MAX_TEXT], delivery="enviada", external_id=external_id,
        idempotency_key=key,
    )  # fmt: skip
    await ctx.session.flush()
    return conversation, session, message


async def ai_reply(ctx: ClinicContext, conversation_id: uuid.UUID, text: str, handoff: str | None = None) -> Message:
    """Resposta do agente; com ``handoff``, encaminha à recepção com o motivo."""
    conversation, session = await _load(ctx, conversation_id)
    if conversation.status != "ia":
        raise InvalidStateError("A IA só responde conversas que estão com ela.")
    if not text.strip():
        raise ValidationError("A resposta da IA não pode estar vazia.", "text")
    message = _message(ctx, session.id, "ia", text.strip(), delivery="pendente")
    if handoff and handoff.strip():
        await _request_handoff(ctx, conversation, session, handoff.strip())
    await ctx.session.flush()
    return message
