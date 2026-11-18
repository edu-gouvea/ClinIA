"""Hub de WebSocket em memória para publicação de eventos em tempo real."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger

if TYPE_CHECKING:
    from fastapi import WebSocket

logger = get_logger(__name__)


class RealtimeHub:
    """Hub de tópicos in-process (single-worker)."""

    def __init__(self) -> None:
        self._topics: dict[str, set[WebSocket]] = defaultdict(set)

    def subscribe(self, topic: str, ws: WebSocket) -> None:
        self._topics[topic].add(ws)

    def unsubscribe(self, topic: str, ws: WebSocket) -> None:
        self._topics[topic].discard(ws)
        if topic in self._topics and not self._topics[topic]:
            del self._topics[topic]

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        """Envia o evento a todos os WebSockets inscritos no tópico."""
        event.setdefault("ts", datetime.now(UTC).isoformat())
        dead: list[WebSocket] = []
        for ws in list(self._topics.get(topic, [])):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.unsubscribe(topic, ws)

    def subscribe_domain_events(self) -> None:
        """Assina eventos de domínio para publicar no tópico da clínica."""
        from app.core.events import get_event_bus

        bus = get_event_bus()

        async def _on_event(event: Any) -> None:
            clinic_id = event.payload.get("clinic_id")
            if clinic_id:
                topic = f"clinic:{clinic_id}"
                await self.publish(topic, {"type": event.name, "data": event.payload})

        for evt_name in [
            "appointment.created",
            "appointment.confirmed",
            "appointment.rejected",
            "appointment.cancelled",
            "handoff.requested",
        ]:
            bus.subscribe(evt_name, _on_event)

    def subscribe_conversation_events(self) -> None:
        """Assina conversation.updated e republica no tópico clinic:{id}."""
        from app.core.events import get_event_bus

        bus = get_event_bus()

        async def _on_conv_event(event: Any) -> None:
            clinic_id = event.payload.get("clinic_id")
            if clinic_id:
                await self.publish(f"clinic:{clinic_id}", {
                    "type": event.name,
                    "data": event.payload,
                })

        bus.subscribe("conversation.updated", _on_conv_event)
