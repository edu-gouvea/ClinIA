"""Agente de IA simulado baseado em palavras-chave."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from app.services.ai.port import AgentContext, AgentReply, ToolCallRecord

if TYPE_CHECKING:
    from app.services.ai.tools.base import ToolRegistry

_TRANSFER_WORDS = ("atendente", "humano", "pessoa", "falar com", "transferir")
_SCHEDULE_WORDS = ("agendar", "marcar", "horário", "horarios", "disponível", "disponivel")
_INSURANCE_WORDS = ("convênio", "convenio", "plano", "seguro")
_KNOWLEDGE_WORDS = ("como", "o que", "quando", "onde", "informação", "duvida", "dúvida")


class FakeAgent:
    """Agente fake baseado em palavras-chave para testes."""

    async def respond(self, context: AgentContext, tools: ToolRegistry) -> AgentReply:
        text = context.last_messages[-1].content.lower() if context.last_messages else ""
        tool_calls: list[ToolCallRecord] = []

        if any(w in text for w in _TRANSFER_WORDS):
            t0 = time.monotonic()
            result = await tools.execute(
                "transfer_to_human", {"reason": "Solicitado pelo paciente"}
            )
            tool_calls.append(ToolCallRecord(
                name="transfer_to_human",
                args={"reason": "Solicitado pelo paciente"},
                result_summary=str(result),
                duration_ms=int((time.monotonic() - t0) * 1000),
            ))
            return AgentReply(
                text="Estou transferindo você para um de nossos atendentes. Aguarde um momento.",
                handoff_requested=True,
                tool_calls=tool_calls,
            )

        if any(w in text for w in _SCHEDULE_WORDS):
            t0 = time.monotonic()
            profs_result = await tools.execute("list_professionals", {})
            tool_calls.append(ToolCallRecord(
                name="list_professionals",
                args={},
                result_summary=str(profs_result),
                duration_ms=int((time.monotonic() - t0) * 1000),
            ))
            if profs_result.get("ok") and profs_result["data"].get("professionals"):
                prof_id = profs_result["data"]["professionals"][0]["id"]
                t0 = time.monotonic()
                slots_result = await tools.execute(
                    "get_available_slots", {"professional_id": prof_id}
                )
                tool_calls.append(ToolCallRecord(
                    name="get_available_slots",
                    args={"professional_id": prof_id},
                    result_summary=str(slots_result),
                    duration_ms=int((time.monotonic() - t0) * 1000),
                ))
                if slots_result.get("ok") and slots_result["data"].get("slots"):
                    slots_text = "\n".join(
                        f"- {s['weekday']}, {s['date']} às {s['time']}"
                        for s in slots_result["data"]["slots"][:3]
                    )
                    return AgentReply(
                        text=f"Próximos horários:\n{slots_text}\nQual prefere?",
                        tool_calls=tool_calls,
                    )

        if any(w in text for w in _INSURANCE_WORDS):
            t0 = time.monotonic()
            ins_result = await tools.execute("list_insurances", {})
            tool_calls.append(ToolCallRecord(
                name="list_insurances",
                args={},
                result_summary=str(ins_result),
                duration_ms=int((time.monotonic() - t0) * 1000),
            ))
            if ins_result.get("ok") and ins_result["data"].get("insurances"):
                names = ", ".join(i["name"] for i in ins_result["data"]["insurances"][:5])
                return AgentReply(
                    text=f"Aceitamos os seguintes convênios: {names}.",
                    tool_calls=tool_calls,
                )

        if any(w in text for w in _KNOWLEDGE_WORDS):
            t0 = time.monotonic()
            search_result = await tools.execute("search_knowledge", {"query": text})
            tool_calls.append(ToolCallRecord(
                name="search_knowledge",
                args={"query": text},
                result_summary=str(search_result),
                duration_ms=int((time.monotonic() - t0) * 1000),
            ))
            if search_result.get("ok") and search_result["data"].get("results"):
                doc = search_result["data"]["results"][0]
                snippet = doc["content"][:300]
                return AgentReply(
                    text=f"Encontrei uma informação:\n\n**{doc['title']}**\n{snippet}",
                    tool_calls=tool_calls,
                )

        return AgentReply(
            text=(
                "Olá! Sou o assistente da clínica. Posso ajudar com:\n"
                "- Agendamentos e horários disponíveis\n"
                "- Informações sobre convênios\n"
                "- Dúvidas sobre nossos serviços\n\n"
                "Como posso ajudá-lo?"
            ),
            tool_calls=tool_calls,
        )
