"""FakeAgent determinístico para testes e demonstração sem chave de API."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.services.ai.port import AgentContext, AgentReply, ToolCallRecord

if TYPE_CHECKING:
    from app.services.ai.tools.base import ToolRegistry

KEYWORDS_HUMAN = ["atendente", "humano", "pessoa", "falar com alguém"]
KEYWORDS_CLINIC = [
    "endereço",
    "endereco",
    "horário de funcionamento",
    "horario de funcionamento",
    "telefone da clínica",
]
KEYWORDS_KNOWLEDGE = [
    "preparo",
    "procedimento",
    "política",
    "politica",
    "informação",
    "informacao",
]
KEYWORDS_INSURANCE = ["convênio", "convenio", "plano", "planos"]
KEYWORDS_SPECIALTY = ["especialidade", "especialidades"]
KEYWORDS_SCHEDULE = [
    "agendar",
    "marcar",
    "horário disponível",
    "horarios disponíveis",
    "horários disponíveis",
    "disponível",
]
KEYWORDS_MY_APPOINTMENTS = ["meus agendamentos", "minha consulta", "minhas consultas"]
KEYWORDS_CANCEL = ["cancelar", "desmarcar"]
KEYWORDS_RESCHEDULE = ["remarcar", "remarcação"]


class FakeAgent:
    """
    Agente determinístico baseado em palavras-chave.

    Detecta a intenção do usuário pela última mensagem e chama as ferramentas
    correspondentes via ToolRegistry. Não usa LLM.
    """

    async def respond(self, context: AgentContext, tools: ToolRegistry) -> AgentReply:
        tool_calls: list[ToolCallRecord] = []
        last_user_msg = ""
        for m in reversed(context.last_messages):
            if m.role == "user":
                last_user_msg = m.content.lower()
                break

        # Transferência para humano
        if any(kw in last_user_msg for kw in KEYWORDS_HUMAN):
            await self._call(
                tools,
                "transfer_to_human",
                {"reason": "Paciente solicitou atendente humano."},
                tool_calls,
            )
            return AgentReply(
                text="Transferindo para um atendente. Aguarde um momento.",
                handoff_requested=True,
                tool_calls=tool_calls,
            )

        # Cancelamento
        if any(kw in last_user_msg for kw in KEYWORDS_CANCEL):
            if tools.scope.patient_id:
                result = await self._call(tools, "list_my_appointments", {}, tool_calls)
                if result.get("ok") and result["data"].get("appointments"):
                    appts = result["data"]["appointments"]
                    lines = "\n".join(
                        f"{i + 1}. {a['specialty_name']} em {a['starts_at'][:10]} ({a['status']})"
                        for i, a in enumerate(appts)
                    )
                    return AgentReply(
                        text=f"Seus agendamentos:\n{lines}\n\nQual deseja cancelar? (informe o ID)",
                        tool_calls=tool_calls,
                    )
            return AgentReply(text="Você não tem agendamentos ativos.", tool_calls=tool_calls)

        # Meus agendamentos
        if any(kw in last_user_msg for kw in KEYWORDS_MY_APPOINTMENTS):
            result = await self._call(tools, "list_my_appointments", {}, tool_calls)
            if result.get("ok"):
                appts = result["data"].get("appointments", [])
                if not appts:
                    return AgentReply(
                        text="Você não tem consultas agendadas.", tool_calls=tool_calls
                    )
                lines = "\n".join(
                    f"- {a['specialty_name']} em {a['starts_at'][:10]} ({a['status']})"
                    for a in appts
                )
                return AgentReply(text=f"Seus agendamentos:\n{lines}", tool_calls=tool_calls)

        # Convênio / plano
        if any(kw in last_user_msg for kw in KEYWORDS_INSURANCE):
            result = await self._call(tools, "list_insurances", {}, tool_calls)
            if result.get("ok"):
                insurances = result["data"].get("insurances", [])
                if not insurances:
                    return AgentReply(
                        text="A clínica não aceita convênios no momento.", tool_calls=tool_calls
                    )
                names = ", ".join(i["name"] for i in insurances)
                return AgentReply(text=f"Convênios aceitos: {names}.", tool_calls=tool_calls)

        # Informações da clínica
        if any(kw in last_user_msg for kw in KEYWORDS_CLINIC):
            result = await self._call(tools, "get_clinic_info", {}, tool_calls)
            if result.get("ok"):
                d = result["data"]
                return AgentReply(
                    text=f"Clínica: {d['name']}\nEndereço: {d.get('address') or 'Não informado'}\n"
                    f"Telefone: {d.get('phone') or 'Não informado'}",
                    tool_calls=tool_calls,
                )

        # Busca na base de conhecimento
        if any(kw in last_user_msg for kw in KEYWORDS_KNOWLEDGE):
            result = await self._call(
                tools, "search_knowledge", {"query": last_user_msg[:100]}, tool_calls
            )
            if result.get("ok") and result["data"].get("results"):
                content = result["data"]["results"][0]["content"]
                return AgentReply(text=content[:300], tool_calls=tool_calls)

        # Agendamento: busca especialidades e slots
        if any(kw in last_user_msg for kw in KEYWORDS_SCHEDULE):
            spec_result = await self._call(tools, "list_specialties", {}, tool_calls)
            if spec_result.get("ok"):
                specialties = spec_result["data"].get("specialties", [])
                matched_spec = None
                for spec in specialties:
                    if spec["name"].lower() in last_user_msg:
                        matched_spec = spec
                        break

                if matched_spec:
                    today = datetime.now(UTC).date()
                    date_to = today + timedelta(days=7)
                    slots_result = await self._call(
                        tools,
                        "get_available_slots",
                        {
                            "specialty_id": matched_spec["id"],
                            "date_from": today.isoformat(),
                            "date_to": date_to.isoformat(),
                        },
                        tool_calls,
                    )
                    if slots_result.get("ok"):
                        slots = slots_result["data"].get("slots", [])[:3]
                        if slots:
                            lines = "\n".join(
                                f"{i + 1}. {s['weekday']} {s['date_local']} às {s['time_local']}"
                                f" ({s['professional_name']})"
                                for i, s in enumerate(slots)
                            )
                            msg = (
                                f"Horários disponíveis para {matched_spec['name']}:"
                                f"\n{lines}\n\nResponda com o número desejado."
                            )
                            return AgentReply(text=msg, tool_calls=tool_calls)
                        return AgentReply(
                            text=f"Não há horários disponíveis para {matched_spec['name']} "
                            "nos próximos 7 dias.",
                            tool_calls=tool_calls,
                        )
                else:
                    if specialties:
                        names = ", ".join(s["name"] for s in specialties)
                        return AgentReply(
                            text=f"Qual especialidade você deseja agendar? Disponíveis: {names}.",
                            tool_calls=tool_calls,
                        )

        # Especialidades
        if any(kw in last_user_msg for kw in KEYWORDS_SPECIALTY):
            result = await self._call(tools, "list_specialties", {}, tool_calls)
            if result.get("ok"):
                specs = result["data"].get("specialties", [])
                names = ", ".join(s["name"] for s in specs)
                return AgentReply(
                    text=(
                        f"Especialidades disponíveis: {names}."
                        if specs
                        else "Nenhuma especialidade cadastrada."
                    ),
                    tool_calls=tool_calls,
                )

        return AgentReply(
            text=(
                "Olá! Posso ajudar com agendamentos, informações sobre a clínica e convênios. "
                "Como posso ajudar?"
            ),
            tool_calls=tool_calls,
        )

    async def _call(
        self,
        tools: ToolRegistry,
        name: str,
        args: dict,
        records: list[ToolCallRecord],
    ) -> dict:
        t0 = time.monotonic()
        result = await tools.execute(name, args)
        duration_ms = int((time.monotonic() - t0) * 1000)
        records.append(
            ToolCallRecord(
                name=name,
                args=args,
                result_summary=str(result)[:100],
                duration_ms=duration_ms,
            )
        )
        return result
