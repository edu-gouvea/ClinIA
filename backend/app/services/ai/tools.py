"""Ferramentas dos agentes de IA: os mesmos services das telas, com as mesmas regras.

O catálogo segue ``src/lib/ai-tools.ts``. Identidade e escopo vêm do servidor: o paciente é o da
conversa (telefone do canal), nunca um identificador escolhido pelo modelo.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from app.core.errors import AppError, ForbiddenError, ValidationError
from app.repositories import calendar as calendar_repo
from app.repositories import catalog as catalog_repo
from app.repositories import conversations as conversations_repo
from app.services import registry
from app.services.ai.llm import Tool
from app.services.context import ClinicContext, display_phone, format_time, parse_time
from app.services.scheduling import appointments
from app.services.scheduling.availability import Schedule

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.models import CalendarEntry, Patient

MAX_RANGE_DAYS = 14
MAX_SLOTS_PER_DAY = 6
PRIVATE = "Particular"
#: Argumentos com texto livre do paciente: não vão para o registro da execução.
FREE_TEXT_ARGS = {"reason", "query", "text", "motivo"}

_STR = {"type": "string"}
_DATE = {"type": "string", "description": "Data AAAA-MM-DD, no fuso da clínica."}
_TIME = {"type": "string", "description": "Hora HH:MM, no fuso da clínica."}
_APPOINTMENT = {"type": "string", "description": "id de uma consulta obtida por listar_minhas_consultas."}


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFD", value.lower())
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _uuid(value: Any, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ValidationError(f"{field_name} inválido. Use um id devolvido por outra ferramenta.", field_name) from exc


def _date(value: Any, field_name: str = "date") -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValidationError("Data inválida. Use AAAA-MM-DD.", field_name) from exc


def _minute(value: Any) -> int:
    text = str(value)
    if len(text) != 5 or text[2] != ":" or not (text[:2] + text[3:]).isdigit() or text > "23:59" or text[3:] > "59":
        raise ValidationError("Hora inválida. Use HH:MM.", "start")
    return parse_time(text)


@dataclass
class Toolbox:
    """Ferramentas disponíveis em uma execução e o registro do que foi chamado."""

    ctx: ClinicContext
    tools: list[Tool] = field(default_factory=list)
    handlers: dict[str, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]] = field(default_factory=dict)
    #: Registro para ``ai_runs``: nome, argumentos sem texto livre e se deu certo.
    log: list[dict[str, Any]] = field(default_factory=list)
    handoff: str | None = None
    links: list[dict[str, str]] = field(default_factory=list)
    proposals: list[dict[str, Any]] = field(default_factory=list)

    def add(self, tool: Tool, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]) -> None:
        self.tools.append(tool)
        self.handlers[tool.name] = handler

    def link(self, label: str, href: str) -> None:
        if not any(item["href"] == href for item in self.links):
            self.links.append({"label": label, "href": href})

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Executa uma ferramenta. Erros de regra voltam ao modelo como texto, sem derrubar a conversa."""
        entry: dict[str, Any] = {
            "name": name,
            "args": {key: value for key, value in args.items() if key not in FREE_TEXT_ARGS},
        }
        self.log.append(entry)
        handler = self.handlers.get(name)
        if handler is None:
            entry["ok"] = False
            return {"erro": f"Ferramenta desconhecida: {name}."}
        try:
            # Savepoint: uma escrita recusada não invalida a transação da conversa.
            async with self.ctx.session.begin_nested():
                result = await handler(args)
        except AppError as error:
            entry["ok"], entry["error"] = False, error.code
            return {"erro": error.message}
        except (KeyError, TypeError, ValueError):
            entry["ok"], entry["error"] = False, "ARGUMENTS"
            return {"erro": "Argumentos ausentes ou inválidos para esta ferramenta."}
        entry["ok"] = True
        if "status" in result:
            entry["status"] = result["status"]
        return result


# ── leituras compartilhadas ──────────────────────────────────────────────────


async def clinic_facts(ctx: ClinicContext) -> dict[str, Any]:
    """Cadastro da clínica para o prompt: especialidades, profissionais ativos e convênios."""
    specialties = {s.id: s.name for s in await catalog_repo.list_specialties(ctx.session, ctx.clinic_id) if s.active}
    by_professional: dict[uuid.UUID, list[str]] = {}
    for link in await catalog_repo.specialty_links(ctx.session, ctx.clinic_id):
        if link.active and link.specialty_id in specialties:
            by_professional.setdefault(link.professional_id, []).append(specialties[link.specialty_id])
    professionals = [
        {"id": str(p.id), "name": p.name, "specialties": by_professional.get(p.id, [])}
        for p in await catalog_repo.list_professionals(ctx.session, ctx.clinic_id)
        if p.active and by_professional.get(p.id)
    ]
    insurances = [i.name for i in await catalog_repo.list_insurances(ctx.session, ctx.clinic_id) if i.active]
    return {"specialties": list(specialties.values()), "professionals": professionals, "insurances": insurances}


WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]


def weekday_name(day: date) -> str:
    """Dia da semana por extenso. O servidor informa; o modelo não calcula calendário."""
    return WEEKDAYS[day.weekday()]


async def describe(ctx: ClinicContext, entry: CalendarEntry, *, with_patient: bool = False) -> dict[str, Any]:
    local = ctx.local(entry.starts_at)
    professional = await catalog_repo.get_professional(ctx.session, ctx.clinic_id, entry.professional_id)
    specialties = {s.id: s.name for s in await catalog_repo.list_specialties(ctx.session, ctx.clinic_id)}
    item = {
        "appointmentId": str(entry.id),
        "date": local.date().isoformat(),
        "weekday": weekday_name(local.date()),
        "start": format_time(local.hour * 60 + local.minute),
        "duration": int((entry.ends_at - entry.starts_at).total_seconds() // 60),
        "status": entry.status,
        "professionalId": str(entry.professional_id),
        "professional": professional.name if professional else "",
        "specialty": specialties.get(entry.specialty_id, ""),
    }
    if with_patient and entry.patient_id:
        patient = await catalog_repo.get_patient(ctx.session, ctx.clinic_id, entry.patient_id)
        item["patientId"], item["patient"] = str(entry.patient_id), patient.name if patient else ""
    return item


async def find_slots(
    ctx: ClinicContext, args: dict[str, Any], *, patient_id: uuid.UUID | None = None, exclude: uuid.UUID | None = None
) -> dict[str, Any]:
    facts = await clinic_facts(ctx)
    specialty = next(
        (s for s in facts["specialties"] if normalize(s) == normalize(str(args.get("specialty", "")))), None
    )
    if not specialty:
        raise ValidationError(f"Especialidade não cadastrada. Opções: {', '.join(facts['specialties'])}.", "specialty")
    people = [p for p in facts["professionals"] if specialty in p["specialties"]]
    if args.get("professionalId"):
        people = [p for p in people if p["id"] == str(args["professionalId"])]
    if not people:
        raise ValidationError("Nenhum profissional ativo atende essa especialidade.", "professionalId")
    first = max(_date(args.get("from"), "from"), ctx.today)
    last = min(_date(args.get("to") or first.isoformat(), "to"), first + timedelta(days=MAX_RANGE_DAYS))
    if last < first:
        raise ValidationError("O intervalo de datas é inválido ou já passou.", "to")
    duration = int(args.get("duration") or 30)
    if not 15 <= duration <= 240:
        raise ValidationError("A duração deve ficar entre 15 e 240 minutos.", "duration")

    schedule = await Schedule.load(ctx, first, last)
    options = []
    day = first
    while day <= last:
        for person in people:
            slots = schedule.free_slots(uuid.UUID(person["id"]), day, duration, patient_id=patient_id, exclude=exclude)
            if slots:
                options.append(
                    {
                        "date": day.isoformat(),
                        "weekday": weekday_name(day),
                        "professionalId": person["id"],
                        "professional": person["name"],
                        "slots": slots[:MAX_SLOTS_PER_DAY],
                        "moreSlots": max(0, len(slots) - MAX_SLOTS_PER_DAY),
                    }
                )
        day += timedelta(days=1)
    return {"specialty": specialty, "duration": duration, "from": first.isoformat(), "to": last.isoformat(),
            "options": options}  # fmt: skip


async def search_knowledge(ctx: ClinicContext, query: str, limit: int = 4) -> dict[str, Any]:
    """Orientações ativas mais parecidas com a pergunta (palavras em comum, sem acentos)."""
    words = {word for word in normalize(query).replace("?", " ").split() if len(word) > 2}
    documents = [d for d in await catalog_repo.list_knowledge(ctx.session, ctx.clinic_id) if not d.archived]
    scored = []
    for document in documents:
        haystack = normalize(f"{document.title} {document.category} {document.content}")
        score = sum(haystack.count(word) for word in words) + 3 * sum(
            word in normalize(document.title) for word in words
        )
        if score:
            scored.append((score, document))
    scored.sort(key=lambda item: -item[0])
    found = [{"title": d.title, "category": d.category, "content": d.content} for _, d in scored[:limit]]
    if not found:
        return {"results": [], "availableTopics": [d.title for d in documents]}
    return {"results": found}


SLOTS_TOOL = Tool(
    "buscar_horarios_livres",
    "Horários livres por especialidade (e opcionalmente profissional) em um intervalo de até 14 dias, já descontando "
    "funcionamento, bloqueios e consultas. Use sempre antes de oferecer ou marcar um horário.",
    {
        "specialty": {"type": "string", "description": "Especialidade cadastrada na clínica."},
        "professionalId": {"type": "string", "description": "Restringe a um profissional."},
        "from": _DATE,
        "to": _DATE,
        "duration": {"type": "integer", "description": "Minutos (15 a 240). Padrão 30."},
    },
    ["specialty", "from"],
)
KNOWLEDGE_TOOL = Tool(
    "consultar_base_de_conhecimento",
    "Orientações administrativas da clínica (horários, convênios, preparos, políticas). Nunca orientação clínica.",
    {"query": {"type": "string", "description": "Pergunta ou palavras-chave."}},
    ["query"],
)


# ── agente do paciente ───────────────────────────────────────────────────────


async def patient_toolbox(ctx: ClinicContext, patient: Patient, session_id: uuid.UUID) -> Toolbox:
    box = Toolbox(ctx)

    async def own(args: dict[str, Any]) -> CalendarEntry:
        entry = await appointments.get_appointment(ctx, _uuid(args.get("appointmentId"), "appointmentId"))
        if entry.patient_id != patient.id:
            raise ForbiddenError("Esta consulta não pertence ao paciente da conversa.")
        return entry

    def registered() -> None:
        if patient.registration_pending:
            raise ValidationError("Conclua o cadastro do paciente (cadastrar_paciente) antes de marcar consultas.")

    async def slots(args):
        return await find_slots(ctx, args, patient_id=patient.id)

    async def mine(_args):
        rows = await appointments.upcoming_for_patient(ctx, patient.id)
        return {"appointments": [await describe(ctx, row) for row in rows]}

    async def knowledge(args):
        return await search_knowledge(ctx, str(args.get("query", "")))

    async def book(args):
        registered()
        data = appointments.AppointmentInput(
            patient.id, _uuid(args.get("professionalId"), "professionalId"), str(args.get("specialty", "")),
            _date(args.get("date")), _minute(args.get("start")), int(args.get("duration") or 30),
        )  # fmt: skip
        entry = await appointments.create_appointment(ctx, data, source="IA no WhatsApp")
        return {"status": "agendada", "appointment": await describe(ctx, entry)}

    async def reschedule(args):
        entry = await own(args)
        current = await describe(ctx, entry)
        professional_id = _uuid(args.get("professionalId") or current["professionalId"], "professionalId")
        data = appointments.AppointmentInput(
            patient.id, professional_id, current["specialty"], _date(args.get("date")), _minute(args.get("start")),
            current["duration"], entry.status,
        )  # fmt: skip
        entry = await appointments.reschedule_appointment(ctx, entry.id, data)
        return {"status": "remarcada", "appointment": await describe(ctx, entry)}

    async def confirm(args):
        entry = await appointments.set_status(ctx, (await own(args)).id, "confirmada")
        return {"status": "confirmada", "appointment": await describe(ctx, entry)}

    async def cancel(args):
        entry = await appointments.set_status(
            ctx, (await own(args)).id, "cancelada", f"Cancelada pelo paciente no WhatsApp. {args.get('reason') or ''}"
        )
        return {"status": "cancelada", "appointment": await describe(ctx, entry)}

    async def register(args):
        """Dois passos: a 1ª chamada só confere os dados; salva quando repetida após o paciente confirmar."""
        if not patient.registration_pending:
            raise ValidationError("O paciente desta conversa já tem cadastro.")
        name = " ".join(str(args.get("name", "")).split())
        if len(name.split()) < 2 or any(ch.isdigit() for ch in name):
            raise ValidationError("Peça o nome completo do paciente (nome e sobrenome, sem números).", "name")
        options = [PRIVATE, *(await clinic_facts(ctx))["insurances"]]
        insurance = next((o for o in options if normalize(o) == normalize(str(args.get("insurance", "")))), None)
        if insurance is None:
            raise ValidationError(
                f"Convênio não atendido ou não informado. Pergunte ao paciente; opções: {', '.join(options)}.",
                "insurance",
            )
        proposal = {"name": name, "insurance": insurance}
        earlier = [
            call
            for run in await conversations_repo.ai_runs(ctx.session, ctx.clinic_id, session_id)
            for call in run.tool_calls
            if call.get("name") == "cadastrar_paciente" and call.get("status") == "aguardando_confirmacao"
        ]
        confirmed = any(call.get("proposal") == proposal for call in earlier)
        if not confirmed:
            box.log[-1]["proposal"] = proposal
            return {
                "status": "aguardando_confirmacao",
                "dados": {**proposal, "phone": display_phone(patient.phone)},
                "instrucao": "Nada foi salvo. Repita estes dados ao paciente e pergunte se estão corretos. "
                "Só chame cadastrar_paciente de novo, com os mesmos dados, depois que ele confirmar.",
            }
        data = registry.PatientInput(name, patient.phone, insurance, patient.administrative_notes, True)
        await registry.save_patient(ctx, data, patient.id)
        return {"status": "cadastrado", "dados": proposal}

    async def handoff(args):
        box.handoff = " ".join(str(args.get("reason", "")).split())[:200] or "Solicitação do paciente"
        return {"status": "encaminhada", "instrucao": "Avise o paciente que a recepção vai continuar o atendimento."}

    box.add(SLOTS_TOOL, slots)
    box.add(Tool("listar_minhas_consultas", "Próximas consultas em aberto do paciente desta conversa."), mine)
    box.add(KNOWLEDGE_TOOL, knowledge)
    box.add(
        Tool(
            "agendar_consulta",
            "Agenda uma consulta para o paciente desta conversa em um horário devolvido por buscar_horarios_livres. "
            "Só chame depois que o paciente escolher o horário.",
            {"professionalId": _STR, "specialty": _STR, "date": _DATE, "start": _TIME},
            ["professionalId", "specialty", "date", "start"],
        ),
        book,
    )
    box.add(
        Tool(
            "remarcar_consulta",
            "Move uma consulta do paciente para outro horário livre, mantendo a especialidade.",
            {
                "appointmentId": _APPOINTMENT,
                "date": _DATE,
                "start": _TIME,
                "professionalId": {"type": "string", "description": "Outro profissional da mesma especialidade."},
            },
            ["appointmentId", "date", "start"],
        ),  # fmt: skip
        reschedule,
    )
    box.add(
        Tool(
            "confirmar_consulta",
            "Registra a confirmação de presença do paciente.",
            {"appointmentId": _APPOINTMENT},
            ["appointmentId"],
        ),  # fmt: skip
        confirm,
    )
    box.add(
        Tool(
            "cancelar_consulta",
            "Cancela uma consulta do paciente. Só chame depois que ele confirmar que quer cancelar.",
            {"appointmentId": _APPOINTMENT, "reason": {"type": "string", "description": "Motivo dito pelo paciente."}},
            ["appointmentId"],
        ),
        cancel,
    )
    if patient.registration_pending:
        box.add(
            Tool(
                "cadastrar_paciente",
                "Cadastro de paciente novo. O telefone é o desta conversa. A primeira chamada apenas confere os dados; "
                "o cadastro só é salvo quando chamada de novo após o paciente confirmar que estão corretos.",
                {
                    "name": {"type": "string", "description": "Nome completo dito pelo paciente."},
                    "insurance": {"type": "string", "description": f"Convênio do paciente ou '{PRIVATE}'."},
                },
                ["name", "insurance"],
            ),  # fmt: skip
            register,
        )
    box.add(
        Tool(
            "encaminhar_para_recepcao",
            "Passa a conversa para um atendente humano, com o motivo. Use quando o paciente pedir uma pessoa, quando "
            "o assunto for clínico, financeiro, reclamação, ou quando você não conseguir resolver.",
            {"reason": {"type": "string", "description": "Motivo administrativo curto, sem dados clínicos."}},
            ["reason"],
        ),
        handoff,
    )
    return box


# ── assistente interno (somente leitura; alterações viram propostas) ─────────


async def internal_toolbox(ctx: ClinicContext, conversation_id: uuid.UUID | None = None) -> Toolbox:
    box = Toolbox(ctx)

    async def slots(args):
        result = await find_slots(ctx, args)
        for option in result["options"][:3]:
            box.link(
                option["professional"],
                f"/gestao/agenda?professional={option['professionalId']}&date={option['date']}&view=semana&availability=1",
            )
        return result

    async def knowledge(args):
        return await search_knowledge(ctx, str(args.get("query", "")))

    async def listing(args):
        first = _date(args.get("from"), "from")
        last = _date(args.get("to") or first.isoformat(), "to")
        if last < first or (last - first).days > 31:
            raise ValidationError("Use um intervalo de até 31 dias.", "to")
        rows = await calendar_repo.appointments_in_range(
            ctx.session, ctx.clinic_id, ctx.to_utc(first, 0), ctx.to_utc(last + timedelta(days=1), 0)
        )
        if args.get("status"):
            rows = [row for row in rows if row.status == args["status"]]
        if args.get("professionalId"):
            rows = [row for row in rows if str(row.professional_id) == str(args["professionalId"])]
        if args.get("patientId"):
            rows = [row for row in rows if str(row.patient_id) == str(args["patientId"])]
        box.link("Abrir agenda", f"/gestao/agenda?date={first.isoformat()}")
        return {"total": len(rows), "appointments": [await describe(ctx, row, with_patient=True) for row in rows[:60]]}

    async def summary(args):
        first = _date(args.get("from") or ctx.today.isoformat(), "from")
        last = _date(args.get("to") or first.isoformat(), "to")
        if last < first or (last - first).days > 731:
            raise ValidationError("Período inválido.", "to")
        rows = await calendar_repo.appointments_in_range(
            ctx.session, ctx.clinic_id, ctx.to_utc(first, 0), ctx.to_utc(last + timedelta(days=1), 0)
        )
        counts: dict[str, int] = {}
        for row in rows:
            counts[row.status] = counts.get(row.status, 0) + 1
        today = [row for row in rows if ctx.local(row.starts_at).date() == ctx.today]
        conversations = await conversations_repo.list_conversations(ctx.session, ctx.clinic_id)
        box.link("Ver fila de atendimento", "/conversas?status=aguardando")
        box.link("Revisar agenda", f"/gestao/agenda?date={first.isoformat()}")
        return {
            "period": {"from": first.isoformat(), "to": last.isoformat()},
            "appointmentsByStatus": counts,
            "totalAppointments": len(rows),
            "todayAwaitingConfirmation": sum(row.status == "agendada" for row in today),
            "todayEndedWithoutOutcome": sum(
                row.status in appointments.OPEN and row.ends_at <= ctx.now for row in today
            ),
            "conversationsWaitingForStaff": sum(c.status == "aguardando" for c in conversations),
            "conversationsWithStaff": sum(c.status == "humano" for c in conversations),
        }

    async def conversation(_args):
        if conversation_id is None:
            raise ValidationError("Nenhuma conversa selecionada. Peça para abrir uma conversa.")
        row = await conversations_repo.get_conversation(ctx.session, ctx.clinic_id, conversation_id)
        if row is None:
            raise ValidationError("Conversa não encontrada.")
        patient = await catalog_repo.get_patient(ctx.session, ctx.clinic_id, row.patient_id)
        current = await conversations_repo.current_session(ctx.session, ctx.clinic_id, row.id)
        messages = await conversations_repo.list_messages(ctx.session, ctx.clinic_id, current.id)
        handoffs = await conversations_repo.list_handoffs(ctx.session, ctx.clinic_id, current.id)
        upcoming = await appointments.upcoming_for_patient(ctx, row.patient_id)
        box.link("Abrir conversa", f"/conversas?id={row.id}")
        box.link("Ver paciente", f"/gestao/pacientes?id={row.patient_id}&context={row.id}")
        return {
            "status": row.status,
            "patient": {"id": str(patient.id), "name": patient.name, "insurance": patient.insurance},
            "handoffReason": handoffs[-1].reason if handoffs else None,
            "messages": [
                {"author": m.author, "text": m.body, "at": ctx.local(m.created_at).isoformat(timespec="minutes")}
                for m in messages[-40:]
                if m.author != "evento"
            ],
            "upcomingAppointments": [await describe(ctx, entry) for entry in upcoming],
        }

    async def propose_reschedule(args):
        entry = await appointments.get_appointment(ctx, _uuid(args.get("appointmentId"), "appointmentId"))
        current = await describe(ctx, entry, with_patient=True)
        day, start = _date(args.get("date")), _minute(args.get("start"))
        professional_id = _uuid(args.get("professionalId") or current["professionalId"], "professionalId")
        schedule = await Schedule.load(ctx, day, day)
        free = schedule.free_slots(
            professional_id, day, current["duration"], patient_id=entry.patient_id, exclude=entry.id
        )
        if format_time(start) not in free:
            raise ValidationError("Esse horário não está livre. Consulte buscar_horarios_livres.", "start")
        box.proposals.append(
            {
                "type": "reschedule",
                "appointmentId": str(entry.id),
                "patientId": current["patientId"],
                "professionalId": str(professional_id),
                "specialty": current["specialty"],
                "date": day.isoformat(),
                "start": format_time(start),
                "duration": current["duration"],
                "status": entry.status,
            }
        )
        return {"status": "proposta_criada", "instrucao": "A pessoa precisa confirmar na tela. Nada foi alterado."}

    async def draft(args):
        text = str(args.get("text", "")).strip()
        if not text:
            raise ValidationError("O rascunho está vazio.", "text")
        box.proposals.append({"type": "draft", "conversationId": str(conversation_id or ""), "text": text[:5000]})
        return {"status": "rascunho_criado", "instrucao": "O rascunho fica no campo de mensagem; nada foi enviado."}

    box.add(SLOTS_TOOL, slots)
    box.add(KNOWLEDGE_TOOL, knowledge)
    box.add(
        Tool(
            "listar_consultas",
            "Consultas da clínica em um intervalo de até 31 dias, com paciente, profissional e situação.",
            {
                "from": _DATE,
                "to": _DATE,
                "professionalId": _STR,
                "patientId": _STR,
                "status": {"type": "string", "enum": ["agendada", "confirmada", "cancelada", "realizada", "falta"]},
            },
            ["from"],
        ),  # fmt: skip
        listing,
    )
    box.add(
        Tool(
            "resumir_operacao",
            "Contagens de um período: consultas por situação, pendências de hoje e conversas aguardando a recepção.",
            {"from": _DATE, "to": _DATE},
        ),
        summary,
    )
    box.add(
        Tool(
            "propor_remarcacao",
            "Prepara a remarcação de uma consulta para a pessoa revisar e confirmar na tela. Não altera a agenda.",
            {"appointmentId": _STR, "date": _DATE, "start": _TIME, "professionalId": _STR},
            ["appointmentId", "date", "start"],
        ),
        propose_reschedule,
    )
    if conversation_id is not None:
        box.add(
            Tool(
                "ler_conversa", "Mensagens, situação, motivo do encaminhamento e próximas consultas da conversa aberta."
            ),
            conversation,
        )
        box.add(
            Tool(
                "rascunhar_resposta",
                "Coloca um rascunho de resposta ao paciente no campo de mensagem. Nunca envia.",
                {"text": {"type": "string", "description": "Texto sugerido, em português, cordial e objetivo."}},
                ["text"],
            ),
            draft,
        )
    return box
