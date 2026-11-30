"""Ponte entre o canal (WhatsApp ou simulador) e as conversas do CRM.

Entrada: mensagem do paciente → conversa → agente de IA (se a conversa está com a IA) → resposta
pelo mesmo canal. Saída: mensagem do atendente → canal → status de entrega. Cada etapa tem a sua
transação: a mensagem do paciente fica gravada mesmo que a IA ou o envio falhem depois.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import enter_clinic, get_session_factory, leave_clinic
from app.core.logging import get_logger
from app.models import Message, Patient
from app.repositories import catalog as catalog_repo
from app.repositories import channel as channel_repo
from app.repositories import conversations as conversations_repo
from app.schemas.channel import (
    Channel,
    DeliveryStatus,
    DeliveryStatusUpdate,
    InboundMessage,
    OutboundMessage,
)
from app.services.ai import agents
from app.services.context import ClinicContext, national_phone
from app.services.conversations import service as conversations
from app.services.whatsapp.store import _should_apply

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.services.ai.llm import LLMProvider
    from app.services.realtime.hub import RealtimeHub
    from app.services.whatsapp.registry import GatewayRegistry

logger = get_logger(__name__)

SessionScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

NEW_CONTACT_NAME = "Novo contato"
NO_TEXT_PLACEHOLDER = "[Mensagem sem texto: áudio, imagem ou outro formato]"
UNSUPPORTED_REPLY = "No momento só consigo entender mensagens de texto. Pode escrever o que precisa?"


def _default_scope() -> AbstractAsyncContextManager[AsyncSession]:
    return get_session_factory()()


class SqlChannelMessageStore:
    """``ChannelMessageStore`` no PostgreSQL: idempotência e janela de 24h sobrevivem a reinícios."""

    def __init__(self, sessions: SessionScope = _default_scope) -> None:
        self._sessions = sessions

    async def claim_inbound(self, msg: InboundMessage) -> bool:
        async with self._sessions() as session:
            await leave_clinic(session)
            claimed = await channel_repo.claim(
                session, msg.channel.value, "inbound", msg.external_id, msg.from_phone, msg.received_at
            )
            await session.commit()
            return claimed

    async def last_inbound_at(self, channel: Channel, phone: str):
        async with self._sessions() as session:
            await leave_clinic(session)
            found = await channel_repo.last_inbound_at(session, channel.value, phone)
            await session.commit()
            return found

    async def register_outbound(self, channel: Channel, external_id: str) -> None:
        async with self._sessions() as session:
            await leave_clinic(session)
            row = await channel_repo.get_outbound(session, channel.value, external_id)
            if row is None:
                await channel_repo.claim(session, channel.value, "outbound", external_id, None, datetime.now(UTC))
                row = await channel_repo.get_outbound(session, channel.value, external_id)
                row.status = DeliveryStatus.PENDING.value
            await session.commit()

    async def update_delivery_status(self, update: DeliveryStatusUpdate) -> bool:
        async with self._sessions() as session:
            await leave_clinic(session)
            row = await channel_repo.get_outbound(session, update.channel.value, update.external_id, lock=True)
            if row is not None and _should_apply(DeliveryStatus(row.status or "pending"), update.status):
                row.status = update.status.value
            await session.commit()
            return row is not None

    async def get_delivery_status(self, channel: Channel, external_id: str) -> DeliveryStatus | None:
        async with self._sessions() as session:
            await leave_clinic(session)
            row = await channel_repo.get_outbound(session, channel.value, external_id)
            await session.commit()
            return DeliveryStatus(row.status) if row and row.status else None


class ChannelBridge:
    """``InboundHandler`` real do módulo de canal e ponto de envio das mensagens do CRM."""

    def __init__(
        self,
        registry: GatewayRegistry,
        settings: Settings,
        hub: RealtimeHub,
        llm: Callable[[], LLMProvider],
        sessions: SessionScope = _default_scope,
    ) -> None:
        self._registry = registry
        self._settings = settings
        self._hub = hub
        self._llm = llm
        self._sessions = sessions
        # Uma mensagem por vez por contato: a IA sempre vê o histórico completo.
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    # ── transações ──────────────────────────────────────────────────────────

    async def _context(self, session: AsyncSession, clinic_id: uuid.UUID | None = None) -> ClinicContext | None:
        """Começa uma transação restrita à clínica. O roteamento acontece antes, como proprietário."""
        await leave_clinic(session)
        if clinic_id is None:
            clinic = await channel_repo.clinic_for_channel(session, self._settings.whatsapp_phone_number_id)
            if clinic is None:
                return None
            clinic_id = clinic.id
        await enter_clinic(session, clinic_id)
        clinic = await catalog_repo.get_clinic(session, clinic_id)
        return ClinicContext(session=session, clinic=clinic) if clinic else None

    async def _commit(self, ctx: ClinicContext) -> None:
        await ctx.session.commit()
        self._hub.publish(ctx.clinic_id, ctx.changed)
        ctx.changed = set()

    # ── entrada ─────────────────────────────────────────────────────────────

    async def handle_incoming(self, msg: InboundMessage) -> None:
        lock = self._locks.setdefault(f"{msg.channel.value}:{msg.from_phone}", asyncio.Lock())
        async with lock:
            received = await self._store_incoming(msg)
            if received is None:
                return
            clinic_id, conversation_id, with_ai = received
            if not with_ai:
                return  # com a recepção: o tempo real já avisou o atendente
            message_id = await self._answer(
                clinic_id, conversation_id, None if msg.type == "text" else UNSUPPORTED_REPLY
            )
            if message_id:
                await self.deliver(clinic_id, message_id)

    async def _store_incoming(self, msg: InboundMessage) -> tuple[uuid.UUID, uuid.UUID, bool] | None:
        async with self._sessions() as session:
            ctx = await self._context(session)
            if ctx is None:
                logger.warning("channel_without_clinic", channel=msg.channel.value)
                return None
            key = f"{msg.channel.value}:{msg.external_id}"
            if await conversations_repo.message_by_key(session, ctx.clinic_id, key):
                await session.commit()
                return None
            patient = await self._patient(ctx, msg)
            text = msg.text if msg.type == "text" and msg.text and msg.text.strip() else NO_TEXT_PLACEHOLDER
            conversation, _, _ = await conversations.receive(
                ctx, patient, text, channel=msg.channel.value, contact_phone=msg.from_phone, external_id=msg.external_id
            )
            ctx.changed.add("conversation")
            result = (ctx.clinic_id, conversation.id, conversation.status == "ia")
            await self._commit(ctx)
            return result

    async def _patient(self, ctx: ClinicContext, msg: InboundMessage) -> Patient:
        """Paciente do telefone; contato desconhecido nasce com cadastro pendente, a concluir pela IA."""
        phone = national_phone(msg.from_phone)
        matches = await catalog_repo.patients_by_phone(ctx.session, ctx.clinic_id, phone)
        if matches:
            # Telefone compartilhado: continua com quem já conversa por este número; senão, o cadastro mais antigo.
            for patient in matches:
                conversation = await conversations_repo.conversation_for_patient(ctx.session, ctx.clinic_id, patient.id)
                if conversation and conversation.contact_phone == msg.from_phone:
                    return patient
            return matches[0]
        patient = Patient(
            clinic_id=ctx.clinic_id,
            id=uuid.uuid4(),
            created_at=ctx.now,
            name=NEW_CONTACT_NAME,
            phone=phone,
            registration_pending=True,
        )
        ctx.session.add(patient)
        ctx.changed.add("patient")
        await ctx.session.flush()
        return patient

    async def _answer(self, clinic_id: uuid.UUID, conversation_id: uuid.UUID, fixed: str | None) -> uuid.UUID | None:
        """Resposta da IA. Qualquer falha vira aviso ao paciente e fila da recepção."""
        async with self._sessions() as session:
            try:
                ctx = await self._context(session, clinic_id)
                if fixed:
                    message = await conversations.ai_reply(ctx, conversation_id, fixed)
                else:
                    limits = agents.Limits(self._settings.agent_max_steps, self._settings.agent_history_messages)
                    message = await agents.reply_to_patient(ctx, self._llm(), conversation_id, limits)
                if message is None:
                    await session.commit()
                    return None
                await self._commit(ctx)
                return message.id
            except Exception as error:  # noqa: BLE001 — o paciente não pode ficar sem resposta
                logger.error("agent_failed", error=type(error).__name__)
                await session.rollback()
            ctx = await self._context(session, clinic_id)
            message = await conversations.ai_reply(ctx, conversation_id, agents.FALLBACK_REPLY, agents.FALLBACK_REASON)
            await self._commit(ctx)
            return message.id

    # ── saída ───────────────────────────────────────────────────────────────

    async def deliver(self, clinic_id: uuid.UUID, message_id: uuid.UUID) -> None:
        """Envia uma mensagem pendente (IA ou atendente) pelo canal da conversa e grava o resultado."""
        async with self._sessions() as session:
            ctx = await self._context(session, clinic_id)
            message = await session.get(Message, message_id) if ctx else None
            if message is None or message.clinic_id != clinic_id or message.delivery != "pendente":
                await session.commit()
                return
            chat = await conversations_repo.session_conversation(session, clinic_id, message.session_id)
            outbound = None
            if chat is not None and chat.channel and chat.contact_phone:
                outbound = OutboundMessage(
                    channel=Channel(chat.channel),
                    to_phone=chat.contact_phone,
                    text=message.body,
                    sender="ai" if message.author == "ia" else "attendant",
                )
            await session.commit()  # não segura transação aberta durante a chamada de rede

            result = await self._registry.send(outbound) if outbound else None
            ctx = await self._context(session, clinic_id)
            message = await session.get(Message, message_id, with_for_update=True)
            ok = bool(result and result.ok)
            external_id = result.external_ids[-1] if result and result.external_ids else None
            await conversations.record_delivery(ctx, message, "enviada" if ok else "falha", external_id)
            await self._commit(ctx)

    async def on_status(self, update: DeliveryStatusUpdate) -> None:
        """Relatório de entrega do canal: só a falha muda algo depois do envio aceito."""
        if update.status is not DeliveryStatus.FAILED:
            return
        async with self._sessions() as session:
            ctx = await self._context(session)
            message = (
                await conversations_repo.message_by_external_id(session, ctx.clinic_id, update.external_id)
                if ctx
                else None
            )
            if message is None:
                await session.commit()
                return
            await conversations.record_delivery(ctx, message, "falha")
            await self._commit(ctx)
