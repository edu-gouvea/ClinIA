"""Agentes de IA com provedor roteirizado: o modelo é falso, as ferramentas e o banco são reais."""

import uuid
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.database import enter_clinic
from app.core.errors import ServiceUnavailableError
from app.models import AiRun, AssistantEntry, CalendarEntry, Clinic, Conversation, Message, Patient, User
from app.seed import seed_demo
from app.services.ai import agents
from app.services.ai.llm import (
    GeminiProvider,
    LLMError,
    LLMResponse,
    ScriptedProvider,
    Tool,
    ToolCall,
    Turn,
    gemini_payload,
    parse_gemini,
)
from app.services.context import ClinicContext
from app.services.conversations import service as conversations

pytestmark = pytest.mark.integration


def say(text: str) -> LLMResponse:
    return LLMResponse(text=text)


def call(tool: str, /, **args) -> LLMResponse:
    return LLMResponse(calls=[ToolCall(tool, args)])


def last_results(provider: ScriptedProvider) -> dict:
    """Resultado das ferramentas entregue ao modelo na última requisição."""
    tool_turn = next(turn for turn in reversed(provider.requests[-1][1]) if turn.role == "tool")
    return dict(tool_turn.results)


@pytest.fixture
async def ctx(db_session):
    clinic_id = await seed_demo(db_session)
    await enter_clinic(db_session, clinic_id)
    return ClinicContext(session=db_session, clinic=await db_session.get(Clinic, clinic_id))


async def _contact(ctx, *, pending: bool, text: str = "Olá"):
    """Paciente novo falando pelo WhatsApp: conversa com a IA e uma mensagem recebida."""
    patient = Patient(
        clinic_id=ctx.clinic_id, id=uuid.uuid4(), name="Novo contato", phone="81900002222", registration_pending=pending
    )
    ctx.session.add(patient)
    await ctx.session.flush()
    conversation, session, _ = await conversations.receive(
        ctx, patient, text, channel="whatsapp", contact_phone="5581900002222"
    )
    return patient, conversation, session


async def _patient_says(ctx, patient, text):
    await conversations.receive(ctx, patient, text, channel="whatsapp", contact_phone="5581900002222")


async def _slot(ctx, provider_requests=None):
    """Primeira opção livre devolvida pela própria ferramenta."""
    from app.services.ai import tools

    facts = await tools.clinic_facts(ctx)
    specialty = facts["specialties"][0]
    start = ctx.today + timedelta(days=1)
    result = await tools.find_slots(ctx, {"specialty": specialty, "from": start.isoformat(),
                                          "to": (start + timedelta(days=10)).isoformat()})  # fmt: skip
    option = result["options"][0]
    return {"professionalId": option["professionalId"], "specialty": specialty, "date": option["date"],
            "start": option["slots"][0]}  # fmt: skip


async def _runs(ctx) -> list[AiRun]:
    return list(await ctx.session.scalars(select(AiRun).order_by(AiRun.created_at, AiRun.id)))


# ── agente do paciente ───────────────────────────────────────────────────────


async def test_agent_books_an_appointment_through_the_same_service(ctx):
    patient, conversation, session = await _contact(ctx, pending=False, text="Quero marcar uma consulta")
    slot = await _slot(ctx)
    provider = ScriptedProvider(
        [
            call("buscar_horarios_livres", specialty=slot["specialty"], **{"from": slot["date"]}),
            call("agendar_consulta", **slot),
            say("Pronto, sua consulta está agendada."),
        ]
    )
    message = await agents.reply_to_patient(ctx, provider, conversation.id)

    assert message.author == "ia" and message.body == "Pronto, sua consulta está agendada."
    assert conversation.status == "ia"
    booked = await ctx.session.scalar(select(CalendarEntry).where(CalendarEntry.patient_id == patient.id))
    assert booked.status == "agendada" and booked.created_by is None
    assert last_results(provider)["agendar_consulta"]["status"] == "agendada"
    # O prompt carrega as regras e os dados da clínica; o histórico começa pelo paciente.
    system, turns, tools = provider.requests[0]
    assert "Nada clínico" in system and slot["specialty"] in system and patient.name in system
    assert turns[0] == Turn("user", "Quero marcar uma consulta")
    assert "cadastrar_paciente" not in {tool.name for tool in tools}

    run = (await _runs(ctx))[-1]
    assert (run.agent, run.outcome, run.provider, run.session_id) == ("patient", "replied", "fake", session.id)
    assert [c["name"] for c in run.tool_calls] == ["buscar_horarios_livres", "agendar_consulta"]
    assert all(c["ok"] for c in run.tool_calls)

    # O mesmo horário, pedido de novo, é recusado pela regra do service e o modelo recebe o erro.
    await _patient_says(ctx, patient, "Marca de novo no mesmo horário")
    provider = ScriptedProvider([call("agendar_consulta", **slot), say("Esse horário não está mais livre.")])
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert "erro" in last_results(provider)["agendar_consulta"]
    assert (await _runs(ctx))[-1].tool_calls[0]["ok"] is False


async def test_agent_cannot_touch_another_patients_appointment(ctx):
    patient, conversation, _ = await _contact(ctx, pending=False, text="Cancela a consulta")
    other = await ctx.session.scalar(
        select(CalendarEntry).where(
            CalendarEntry.kind == "appointment", CalendarEntry.status == "agendada", CalendarEntry.starts_at > ctx.now
        )
    )
    provider = ScriptedProvider(
        [
            call("cancelar_consulta", appointmentId=str(other.id), reason="pedido"),
            call("remarcar_consulta", appointmentId=str(other.id), date="2030-01-01", start="10:00"),
            call("confirmar_consulta", appointmentId="não-é-uuid"),
            call("listar_minhas_consultas"),
            say("Não encontrei consultas suas."),
        ]
    )
    await agents.reply_to_patient(ctx, provider, conversation.id)
    await ctx.session.refresh(other)
    assert other.status == "agendada"
    run = (await _runs(ctx))[-1]
    assert [c.get("error") for c in run.tool_calls[:3]] == ["FORBIDDEN", "FORBIDDEN", "VALIDATION_ERROR"]
    assert "reason" not in run.tool_calls[0]["args"]  # texto livre do paciente não entra no registro
    assert last_results(provider)["listar_minhas_consultas"] == {"appointments": []}


async def test_agent_reschedules_confirms_and_cancels_own_appointment(ctx):
    patient, conversation, _ = await _contact(ctx, pending=False, text="Quero marcar")
    slot = await _slot(ctx)
    await agents.reply_to_patient(ctx, ScriptedProvider([call("agendar_consulta", **slot), say("Agendado.")]),
                                  conversation.id)  # fmt: skip
    entry = await ctx.session.scalar(select(CalendarEntry).where(CalendarEntry.patient_id == patient.id))
    new = await _slot(ctx)
    assert (new["date"], new["start"]) != (slot["date"], slot["start"])

    await _patient_says(ctx, patient, "Pode remarcar e confirmar?")
    provider = ScriptedProvider(
        [
            call("remarcar_consulta", appointmentId=str(entry.id), date=new["date"], start=new["start"],
                 professionalId=new["professionalId"]),
            call("confirmar_consulta", appointmentId=str(entry.id)),
            say("Remarcada e confirmada."),
        ]
    )  # fmt: skip
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert entry.status == "confirmada"
    assert ctx.local(entry.starts_at).strftime("%Y-%m-%d %H:%M") == f"{new['date']} {new['start']}"

    await _patient_says(ctx, patient, "Na verdade cancela, vou viajar")
    provider = ScriptedProvider([call("cancelar_consulta", appointmentId=str(entry.id), reason="viagem"), say("Ok.")])
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert entry.status == "cancelada" and "viagem" in entry.reason


async def test_new_patient_is_registered_only_after_confirming_the_data(ctx):
    patient, conversation, _ = await _contact(ctx, pending=True, text="Oi, quero marcar consulta")
    slot = await _slot(ctx)
    data = {"name": "  joana   prado ", "insurance": "particular"}

    provider = ScriptedProvider(
        [
            call("agendar_consulta", **slot),  # sem cadastro não agenda
            call("cadastrar_paciente", name="Joana", insurance="Particular"),  # falta sobrenome
            call("cadastrar_paciente", name="Joana Prado", insurance="Plano Inexistente"),
            call("cadastrar_paciente", **data),
            call("cadastrar_paciente", **data),  # repetir na mesma rodada não vale como confirmação
            say("Confere? Joana Prado, particular, telefone (81) 90000-2222."),
        ]
    )
    await agents.reply_to_patient(ctx, provider, conversation.id)
    system, _, tools = provider.requests[0]
    assert "contato novo" in system and "cadastrar_paciente" in {tool.name for tool in tools}
    run = (await _runs(ctx))[-1]
    assert [c["ok"] for c in run.tool_calls] == [False, False, False, True, True]
    assert [c.get("status") for c in run.tool_calls[3:]] == ["aguardando_confirmacao"] * 2
    assert patient.registration_pending and patient.name == "Novo contato"
    assert await ctx.session.scalar(select(CalendarEntry).where(CalendarEntry.patient_id == patient.id)) is None

    # Dados diferentes dos conferidos não são salvos: volta a pedir confirmação.
    await _patient_says(ctx, patient, "Na verdade é Joana Prado Lima")
    provider = ScriptedProvider([call("cadastrar_paciente", name="Joana Prado Lima", insurance="Particular"),
                                 say("Confere agora?")])  # fmt: skip
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert patient.registration_pending

    await _patient_says(ctx, patient, "Sim, está correto")
    provider = ScriptedProvider(
        [
            call("cadastrar_paciente", name="Joana Prado Lima", insurance="Particular"),
            call("agendar_consulta", **slot),
            say("Cadastro feito e consulta agendada."),
        ]
    )
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert last_results(provider)["agendar_consulta"]["status"] == "agendada"
    assert not patient.registration_pending
    assert (patient.name, patient.insurance, patient.phone) == ("Joana Prado Lima", "Particular", "81900002222")
    assert await ctx.session.scalar(select(CalendarEntry).where(CalendarEntry.patient_id == patient.id))


async def test_handoff_requested_by_the_agent(ctx):
    _, conversation, session = await _contact(ctx, pending=False, text="Estou com dor no peito, o que eu tomo?")
    provider = ScriptedProvider(
        [
            call("encaminhar_para_recepcao", reason="Paciente pediu orientação clínica"),
            say("Não posso orientar sobre saúde. Em urgência, ligue 192. A recepção vai continuar por aqui."),
        ]
    )
    message = await agents.reply_to_patient(ctx, provider, conversation.id)
    assert conversation.status == "aguardando" and "192" in message.body
    handoffs = await conversations.repo.list_handoffs(ctx.session, ctx.clinic_id, session.id)
    assert handoffs[-1].reason == "Paciente pediu orientação clínica"
    assert (await _runs(ctx))[-1].outcome == "handoff"
    # Com a recepção, a IA não responde mais.
    assert await agents.reply_to_patient(ctx, ScriptedProvider([say("x")]), conversation.id) is None


@pytest.mark.parametrize("failure", ["provider", "loop", "empty"])
async def test_llm_failure_hands_off_instead_of_leaving_the_patient_unanswered(ctx, failure):
    _, conversation, _ = await _contact(ctx, pending=False)
    script = {
        "provider": [LLMError("HTTP 503")],
        "loop": [call("listar_minhas_consultas")] * 3,
        "empty": [say("   ")],
    }[failure]
    message = await agents.reply_to_patient(ctx, ScriptedProvider(script), conversation.id, agents.Limits(max_steps=3))
    assert message.body == agents.FALLBACK_REPLY and conversation.status == "aguardando"
    run = (await _runs(ctx))[-1]
    assert run.outcome == "error"
    if failure == "loop":
        assert run.error == "max_steps"


async def test_unconfigured_provider_hands_off(ctx):
    _, conversation, _ = await _contact(ctx, pending=False)
    await agents.reply_to_patient(ctx, ScriptedProvider(), conversation.id)
    assert conversation.status == "aguardando"


async def test_history_merges_roles_and_knowledge_search(ctx):
    patient, conversation, _ = await _contact(ctx, pending=False, text="Oi")
    await _patient_says(ctx, patient, "Vocês aceitam convênio?")
    provider = ScriptedProvider([call("consultar_base_de_conhecimento", query="convênio"), say("Sim.")])
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert provider.requests[0][1][0] == Turn("user", "Oi\nVocês aceitam convênio?")
    found = last_results(provider)["consultar_base_de_conhecimento"]["results"]
    assert found and any("onv" in item["title"] + item["content"] for item in found)

    await _patient_says(ctx, patient, "E estacionamento para helicóptero?")
    provider = ScriptedProvider([call("consultar_base_de_conhecimento", query="heliponto"), say("Não sei.")])
    await agents.reply_to_patient(ctx, provider, conversation.id)
    assert last_results(provider)["consultar_base_de_conhecimento"]["results"] == []
    # A resposta anterior da IA entra como turno do modelo.
    assert [turn.role for turn in provider.requests[0][1][:3]] == ["user", "model", "user"]


async def test_runs_never_store_message_text(ctx):
    _, conversation, _ = await _contact(ctx, pending=False, text="segredo-do-paciente")
    await agents.reply_to_patient(
        ctx,
        ScriptedProvider(
            [call("consultar_base_de_conhecimento", query="segredo-do-paciente"), say("resposta-secreta")]
        ),
        conversation.id,
    )
    run = (await _runs(ctx))[-1]
    assert "segredo" not in str(run.tool_calls) and "secreta" not in str(run.tool_calls)


# ── assistente interno ───────────────────────────────────────────────────────


@pytest.fixture
async def staff(ctx):
    user = await ctx.session.scalar(select(User).where(User.clinic_id == ctx.clinic_id, User.role == "attendant"))
    return ClinicContext(session=ctx.session, clinic=ctx.clinic, actor=user)


async def test_assistant_answers_from_tools_and_saves_history(staff):
    today = staff.today.isoformat()
    provider = ScriptedProvider(
        [call("resumir_operacao", **{"from": today, "to": today}), say("Há conversas aguardando a recepção.")]
    )
    answer = await agents.ask_assistant(staff, provider, "O que ficou pendente hoje?", context="Início", period="Hoje")
    summary = last_results(provider)["resumir_operacao"]
    assert summary["conversationsWaitingForStaff"] >= 1 and summary["totalAppointments"] >= 1
    assert answer.entry.answer == "Há conversas aguardando a recepção." and answer.proposals == []
    assert {"label": "Ver fila de atendimento", "href": "/conversas?status=aguardando"} in answer.entry.links
    saved = await staff.session.scalar(select(AssistantEntry).where(AssistantEntry.user_id == staff.actor.id))
    assert saved.question == "O que ficou pendente hoje?" and saved.context == "Início"
    system, _, tools = provider.requests[0]
    assert "somente leitura" in system and staff.actor.name in system
    names = {tool.name for tool in tools}
    # Sem ferramentas de escrita nem as de conversa quando nenhuma conversa está aberta.
    assert names == {"buscar_horarios_livres", "consultar_base_de_conhecimento", "listar_consultas",
                     "resumir_operacao", "propor_remarcacao"}  # fmt: skip
    run = (await _runs(staff))[-1]
    assert (run.agent, run.user_id, run.session_id) == ("internal", staff.actor.id, None)


async def test_assistant_proposes_but_never_changes(staff):
    entry = await staff.session.scalar(
        select(CalendarEntry)
        .where(CalendarEntry.kind == "appointment", CalendarEntry.status == "agendada",
               CalendarEntry.starts_at > staff.now + timedelta(days=1))
        .order_by(CalendarEntry.starts_at)
    )  # fmt: skip
    before = entry.starts_at
    from app.services.ai import tools

    described = await tools.describe(staff, entry)
    day = staff.today + timedelta(days=1)
    free = await tools.find_slots(
        staff, {"specialty": described["specialty"], "professionalId": described["professionalId"],
                "from": day.isoformat(), "to": (day + timedelta(days=10)).isoformat()},
        patient_id=entry.patient_id, exclude=entry.id,
    )  # fmt: skip
    option = free["options"][0]
    # O dia da semana vem do servidor: o modelo não calcula calendário.
    assert option["weekday"] == tools.weekday_name(date.fromisoformat(option["date"]))
    assert described["weekday"] == tools.weekday_name(date.fromisoformat(described["date"]))
    waiting = await staff.session.scalar(select(Conversation).where(Conversation.status == "aguardando"))
    provider = ScriptedProvider(
        [
            call("propor_remarcacao", appointmentId=str(entry.id), date=option["date"], start="03:00"),
            call("propor_remarcacao", appointmentId=str(entry.id), date=option["date"], start=option["slots"][0]),
            call("ler_conversa"),
            call("rascunhar_resposta", text="Olá! Temos este horário disponível."),
            say("Preparei a remarcação e um rascunho."),
        ]
    )
    answer = await agents.ask_assistant(staff, provider, "Remarque e responda", conversation_id=waiting.id)

    await staff.session.refresh(entry)
    assert entry.starts_at == before  # nada mudou
    messages = await staff.session.scalars(select(Message).where(Message.body.contains("Temos este horário")))
    assert list(messages) == []  # nada foi enviado
    reschedule, draft = answer.proposals
    assert reschedule["type"] == "reschedule" and reschedule["appointmentId"] == str(entry.id)
    assert (reschedule["date"], reschedule["start"]) == (option["date"], option["slots"][0])
    assert draft == {"type": "draft", "conversationId": str(waiting.id), "text": "Olá! Temos este horário disponível."}
    run = (await _runs(staff))[-1]
    assert [c["ok"] for c in run.tool_calls] == [False, True, True, True]
    assert "text" not in run.tool_calls[3]["args"]
    conversation = next(
        turn for turn in provider.requests[3][1] if turn.role == "tool" and turn.results[0][0] == "ler_conversa"
    )
    assert conversation.results[0][1]["messages"]


async def test_assistant_validation_and_provider_failure(staff):
    from app.core.errors import NotFoundError, ValidationError

    with pytest.raises(ValidationError):
        await agents.ask_assistant(staff, ScriptedProvider(), "  ")
    with pytest.raises(NotFoundError):
        await agents.ask_assistant(staff, ScriptedProvider(), "Resuma", conversation_id=uuid.uuid4())
    with pytest.raises(ServiceUnavailableError):
        await agents.ask_assistant(staff, ScriptedProvider([LLMError("HTTP 429")]), "O que há hoje?")


async def test_assistant_route(client, db_session):
    await seed_demo(db_session)
    login = await client.post(
        "/api/v1/auth/login", json={"email": "rafael@florescer.example", "password": "clinia-demo"}
    )
    headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
    app = client._transport.app
    app.state.llm = ScriptedProvider([say("Tudo em ordem.")])
    response = await client.post("/api/v1/assistant", json={"question": "Como está hoje?", "context": "Início"},
                                 headers=headers)  # fmt: skip
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["entry"]["answer"] == "Tudo em ordem." and body["proposals"] == []
    snapshot = (await client.get("/api/v1/snapshot", headers=headers)).json()
    assert [e["id"] for e in snapshot["assistantHistory"]] == [body["entry"]["id"]]

    app.state.llm = ScriptedProvider()  # sem chave configurada
    failed = await client.post("/api/v1/assistant", json={"question": "E agora?"}, headers=headers)
    assert failed.status_code == 503 and failed.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert (await client.post("/api/v1/assistant", json={"question": "x"})).status_code == 401


# ── provedor Gemini (HTTP falso) ─────────────────────────────────────────────

TOOLS = [Tool("listar_minhas_consultas", "Lista."), Tool("buscar", "Busca.", {"q": {"type": "string"}}, ["q"])]


def test_gemini_payload_and_parsing():
    raw = [{"functionCall": {"name": "buscar", "args": {"q": "a"}}, "thoughtSignature": "sig"}]
    turns = [
        Turn("user", "Oi"),
        Turn("model", calls=[ToolCall("buscar", {"q": "a"})], raw=raw),
        Turn("tool", results=[("buscar", {"ok": True})]),
    ]
    payload = gemini_payload("regras", turns, TOOLS)
    assert payload["systemInstruction"] == {"parts": [{"text": "regras"}]}
    assert [c["role"] for c in payload["contents"]] == ["user", "model", "user"]
    assert payload["contents"][1]["parts"] == raw  # assinatura de raciocínio preservada
    assert payload["contents"][2]["parts"] == [{"functionResponse": {"name": "buscar", "response": {"ok": True}}}]
    declarations = payload["tools"][0]["functionDeclarations"]
    assert "parameters" not in declarations[0] and declarations[1]["parameters"]["required"] == ["q"]

    parsed = parse_gemini(
        {
            "candidates": [{"content": {"parts": [{"text": "pensando", "thought": True}, {"text": "Olá"}, *raw]}}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3},
        }
    )
    assert parsed.text == "Olá" and parsed.calls == [ToolCall("buscar", {"q": "a"})]
    assert (parsed.input_tokens, parsed.output_tokens) == (10, 3)
    for bad in ({}, {"candidates": [{"content": {"parts": []}, "finishReason": "SAFETY"}]}):
        with pytest.raises(LLMError):
            parse_gemini(bad)


async def test_gemini_provider_http():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"] = str(request.url), request.headers["x-goog-api-key"]
        if "falha" in request.content.decode():
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Olá!"}]}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = GeminiProvider("chave", "gemini-2.5-flash", "https://exemplo.test/", 5, client, sleep=sleep)
    response = await provider.generate("regras", [Turn("user", "Oi")], TOOLS)
    assert response.text == "Olá!" and seen["key"] == "chave"
    assert seen["url"] == "https://exemplo.test/v1beta/models/gemini-2.5-flash:generateContent"
    with pytest.raises(LLMError, match="HTTP 429"):
        await provider.generate("regras", [Turn("user", "falha")], [])
    assert waits == [2.0, 4.0]  # duas novas tentativas antes de desistir
    with pytest.raises(LLMError):
        GeminiProvider("", "m", "https://exemplo.test", 5)
    await provider.aclose()


async def test_gemini_provider_waits_and_retries_on_rate_limit():
    """Limite por minuto (429) ou sobrecarga (503): espera o que o Gemini pedir, com teto, e tenta de novo."""
    answers = [
        httpx.Response(429, json={"error": {"details": [{"@type": "RetryInfo", "retryDelay": "13s"}]}}),
        httpx.Response(503, json={"error": {"details": [{"@type": "RetryInfo", "retryDelay": "90s"}]}}),
        httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Olá!"}]}}]}),
    ]
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: answers.pop(0)))
    provider = GeminiProvider("chave", "m", "https://exemplo.test", 5, client, sleep=sleep)
    assert (await provider.generate("regras", [Turn("user", "Oi")], [])).text == "Olá!"
    assert waits == [13.0, 15.0]

    # Erro que não é passageiro não é repetido.
    answers.append(httpx.Response(400, json={"error": {}}))
    with pytest.raises(LLMError, match="HTTP 400"):
        await provider.generate("regras", [Turn("user", "Oi")], [])
    assert len(waits) == 2
    await provider.aclose()
