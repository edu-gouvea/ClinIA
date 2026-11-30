"""Tempo real: avisa os navegadores de uma clínica que algo mudou.

O aviso leva só os tópicos alterados (nunca dados de paciente nem texto de mensagem); o CRM
recarrega o snapshot. Em memória: vale para um processo da API.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uuid

QUEUE_SIZE = 32


class RealtimeHub:
    def __init__(self) -> None:
        self._subscribers: dict[uuid.UUID, set[asyncio.Queue]] = defaultdict(set)

    def subscribe(self, clinic_id: uuid.UUID) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers[clinic_id].add(queue)
        return queue

    def unsubscribe(self, clinic_id: uuid.UUID, queue: asyncio.Queue) -> None:
        self._subscribers[clinic_id].discard(queue)
        if not self._subscribers[clinic_id]:
            del self._subscribers[clinic_id]

    def publish(self, clinic_id: uuid.UUID, topics: set[str]) -> None:
        if not topics:
            return
        event: dict[str, Any] = {"type": "changed", "topics": sorted(topics)}
        for queue in list(self._subscribers.get(clinic_id, ())):
            # Cliente lento: descarta o aviso mais antigo; o próximo já o faz recarregar.
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(event)

    def count(self, clinic_id: uuid.UUID) -> int:
        return len(self._subscribers.get(clinic_id, ()))
