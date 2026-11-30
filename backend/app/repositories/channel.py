"""Tabela ``channel_messages``: idempotência do webhook, janela de 24h e status de entrega.

Sem ``clinic_id``: a mensagem chega antes de a clínica ser conhecida. Não guarda texto.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChannelMessage, Clinic


async def claim(
    session: AsyncSession, channel: str, direction: str, external_id: str, phone: str | None, occurred_at: datetime
) -> bool:
    """Registra o id externo; ``False`` se já existia."""
    statement = (
        insert(ChannelMessage)
        .values(channel=channel, direction=direction, external_id=external_id, phone=phone, occurred_at=occurred_at)
        .on_conflict_do_nothing()
        .returning(ChannelMessage.external_id)
    )
    return (await session.execute(statement)).first() is not None


async def last_inbound_at(session: AsyncSession, channel: str, phone: str) -> datetime | None:
    query = select(ChannelMessage.occurred_at).where(
        ChannelMessage.channel == channel, ChannelMessage.direction == "inbound", ChannelMessage.phone == phone
    )
    return await session.scalar(query.order_by(ChannelMessage.occurred_at.desc()).limit(1))


async def get_outbound(session: AsyncSession, channel: str, external_id: str, *, lock: bool = False):
    query = select(ChannelMessage).where(
        ChannelMessage.channel == channel,
        ChannelMessage.direction == "outbound",
        ChannelMessage.external_id == external_id,
    )
    return await session.scalar(query.with_for_update() if lock else query)


async def clinic_for_channel(session: AsyncSession, phone_number_id: str) -> Clinic | None:
    """Clínica dona do número do WhatsApp; sem número configurado, a clínica mais antiga."""
    if phone_number_id:
        found = await session.scalar(select(Clinic).where(Clinic.whatsapp_phone_number_id == phone_number_id))
        if found:
            return found
    return await session.scalar(select(Clinic).order_by(Clinic.created_at, Clinic.id).limit(1))
