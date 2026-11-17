"""Canal simulador: publica no hub em vez de enviar para WhatsApp."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.services.realtime.hub import RealtimeHub


class SimulatorChannel:
    name = "simulator"

    def __init__(self, hub: RealtimeHub) -> None:
        self._hub = hub

    async def send(
        self,
        conversation: Conversation,
        text: str,
    ) -> tuple[str | None, str]:
        """Publica mensagem de saída no hub do simulador."""
        external_id = str(uuid.uuid4())
        topic = f"simulator:{conversation.clinic_id}:{conversation.contact_phone}"
        await self._hub.publish(topic, {
            "type": "message.created",
            "data": {
                "direction": "outbound",
                "sender_type": "agent",
                "content": text,
                "external_id": external_id,
                "created_at": datetime.now(UTC).isoformat(),
            },
        })
        return external_id, "delivered"
