"""Abstrações de canal de mensagens."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from datetime import datetime

    from app.models.conversation import Conversation


@dataclass
class InboundMessage:
    channel: str
    channel_account_id: str
    external_id: str | None
    from_phone: str
    from_name: str | None
    text: str
    received_at: datetime


class ChannelAdapter(Protocol):
    name: str

    async def send(
        self,
        conversation: Conversation,
        text: str,
    ) -> tuple[str | None, str]:
        """Envia mensagem e devolve (external_id | None, delivery_status)."""
        ...


_registry: dict[str, ChannelAdapter] = {}


def register_channel(adapter: ChannelAdapter) -> None:
    _registry[adapter.name] = adapter


def get_channel(name: str) -> ChannelAdapter | None:
    return _registry.get(name)
