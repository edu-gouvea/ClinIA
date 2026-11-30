"""Canal ligado às conversas: simulador e webhook → conversa → IA → resposta; atendente → canal."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.database import enter_clinic, leave_clinic
from app.models import AiRun, ChannelMessage, Conversation, Message, Patient
from app.schemas.channel import Channel, DeliveryStatus, DeliveryStatusUpdate, InboundMessage, SendResult
from app.seed import seed_demo
from app.services.ai import agents
from app.services.ai.llm import LLMResponse, ScriptedProvider, ToolCall
from app.services.conversations.channel import NEW_CONTACT_NAME, UNSUPPORTED_REPLY

pytestmark = pytest.mark.integration

SIM = "/api/v1/simulator/messages"
PHONE = "5581900003333"


@pytest.fixture
async def app_ctx(client, db_session):
    clinic_id = await seed_demo(db_session)
    await db_session.commit()
    app = client._transport.app
    login = await client.post(
        "/api/v1/auth/login", json={"email": "rafael@florescer.example", "password": "clinia-demo"}
    )
    headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
    return app, clinic_id, headers


async def _rows(db_session, clinic_id, model, *where):
    await leave_clinic(db_session)
    await enter_clinic(db_session, clinic_id)
    return list(await db_session.scalars(select(model).where(*where)))


async def _conversation(db_session, clinic_id, phone=PHONE) -> Conversation:
    (conversation,) = await _rows(db_session, clinic_id, Conversation, Conversation.contact_phone == phone)
    await db_session.refresh(conversation)
    return conversation


async def _messages(db_session, clinic_id, conversation) -> list[Message]:
    from app.repositories import conversations as repo

    session = await repo.current_session(db_session, clinic_id, conversation.id)
    messages = await repo.list_messages(db_session, clinic_id, session.id)
    for message in messages:
        await db_session.refresh(message)
    return messages


async def _replies(client, phone=PHONE) -> list[str]:
    response = await client.get(SIM, params={"phone": phone})
    return [item["text"] for item in response.json()["messages"]]


async def test_new_contact_talks_to_the_agent_through_the_simulator(client, db_session, app_ctx):
    app, clinic_id, headers = app_ctx
    app.state.llm = ScriptedProvider([LLMResponse(text="Olá! Como posso ajudar?")])
    events = app.state.realtime.subscribe(clinic_id)

    sent = await client.post(SIM, json={"phone": PHONE, "name": "Contato", "text": "Oi, quero marcar"})
    assert sent.status_code == 201
    assert await _replies(client) == ["Olá! Como posso ajudar?"]

    (patient,) = await _rows(db_session, clinic_id, Patient, Patient.phone == "81900003333")
    assert patient.registration_pending and patient.name == NEW_CONTACT_NAME
    conversation = await _conversation(db_session, clinic_id)
    assert (conversation.status, conversation.channel) == ("ia", "simulator")
    patient_message, reply = await _messages(db_session, clinic_id, conversation)
    assert (patient_message.author, patient_message.body) == ("paciente", "Oi, quero marcar")
    assert (reply.author, reply.delivery, reply.external_id is not None) == ("ia", "enviada", True)
    assert "contato novo" in app.state.llm.requests[0][0]
    assert len(await _rows(db_session, clinic_id, AiRun, AiRun.agent == "patient")) == 1
    # O CRM é avisado pelo tempo real e a conversa aparece no snapshot.
    topics = set()
    while not events.empty():
        topics |= set(events.get_nowait()["topics"])
    assert {"conversation", "patient"} <= topics
    snapshot = (await client.get("/api/v1/snapshot", headers=headers)).json()
    assert any(c["id"] == str(conversation.id) for c in snapshot["conversations"])


async def test_known_patient_is_recognised_and_duplicates_are_ignored(client, db_session, app_ctx):
    app, clinic_id, _ = app_ctx
    talking = {c.patient_id for c in await _rows(db_session, clinic_id, Conversation)}
    known = next(p for p in await _rows(db_session, clinic_id, Patient) if p.id not in talking)
    known_id, known_name = known.id, known.name
    phone = f"55{known.phone}"
    app.state.llm = ScriptedProvider([LLMResponse(text="Oi!")])
    bridge = app.state.channel_bridge
    msg = InboundMessage(channel=Channel.SIMULATOR, external_id="dup-1", from_phone=phone, contact_name=None,
                         type="text", text="Olá", received_at=datetime.now(UTC))  # fmt: skip
    dispatcher = app.state.whatsapp.dispatcher
    assert await dispatcher.dispatch(msg) is True
    assert await dispatcher.dispatch(msg) is False  # mesmo id externo: ignorada
    await bridge.handle_incoming(msg)  # mesmo sem o registro do canal, a conversa não duplica
    conversation = await _conversation(db_session, clinic_id, phone)
    assert conversation.patient_id == known_id
    assert [m.author for m in await _messages(db_session, clinic_id, conversation)][-2:] == ["paciente", "ia"]
    assert known_name in app.state.llm.requests[0][0]
    await leave_clinic(db_session)
    stored = await db_session.scalars(select(ChannelMessage).where(ChannelMessage.external_id == "dup-1"))
    assert len(list(stored)) == 1


async def test_handoff_then_attendant_answers_through_the_channel(client, db_session, app_ctx):
    app, clinic_id, headers = app_ctx
    app.state.llm = ScriptedProvider(
        [
            LLMResponse(calls=[ToolCall("encaminhar_para_recepcao", {"reason": "Pediu atendente"})]),
            LLMResponse(text="Vou chamar a recepção."),
        ]
    )
    await client.post(SIM, json={"phone": PHONE, "text": "Quero falar com uma pessoa"})
    conversation = await _conversation(db_session, clinic_id)
    assert conversation.status == "aguardando"

    # Com a recepção, novas mensagens não acionam a IA.
    app.state.llm = ScriptedProvider()
    await client.post(SIM, json={"phone": PHONE, "text": "Alguém aí?"})
    assert await _replies(client) == ["Vou chamar a recepção."]
    assert app.state.llm.requests == []

    base = f"/api/v1/conversations/{conversation.id}"
    assert (await client.post(f"{base}/claim", headers=headers)).status_code == 200
    key = str(uuid.uuid4())
    sent = await client.post(f"{base}/messages", json={"text": "Oi, aqui é o Rafael.", "messageId": key},
                             headers=headers)  # fmt: skip
    assert sent.status_code == 200 and sent.json()["delivery"] == "pendente"
    assert (await _replies(client))[-1] == "Oi, aqui é o Rafael."
    last = (await _messages(db_session, clinic_id, await _conversation(db_session, clinic_id)))[-1]
    assert (last.author, last.delivery) == ("humano", "enviada")
    # Repetir a mesma mensagem não envia de novo.
    await client.post(f"{base}/messages", json={"text": "Oi, aqui é o Rafael.", "messageId": key}, headers=headers)
    assert (await _replies(client)).count("Oi, aqui é o Rafael.") == 1


async def test_send_failure_and_late_failure_report(client, db_session, app_ctx):
    app, clinic_id, _ = app_ctx
    registry = app.state.whatsapp.registry

    class Failing:
        async def send_text(self, msg):
            return SendResult(ok=False, reason="network_error")

    working = registry.get(Channel.SIMULATOR)
    registry.register(Channel.SIMULATOR, Failing())
    app.state.llm = ScriptedProvider([LLMResponse(text="Olá!")])
    await client.post(SIM, json={"phone": PHONE, "text": "Oi"})
    conversation = await _conversation(db_session, clinic_id)
    assert (await _messages(db_session, clinic_id, conversation))[-1].delivery == "falha"

    registry.register(Channel.SIMULATOR, working)
    app.state.llm = ScriptedProvider([LLMResponse(text="Olá de novo!")])
    await client.post(SIM, json={"phone": PHONE, "text": "Oi?"})
    reply = (await _messages(db_session, clinic_id, conversation))[-1]
    assert reply.delivery == "enviada"
    # O canal avisa depois que a entrega falhou.
    update = DeliveryStatusUpdate(channel=Channel.SIMULATOR, external_id=reply.external_id,
                                  status=DeliveryStatus.FAILED, recipient_phone=PHONE,
                                  timestamp=datetime.now(UTC))  # fmt: skip
    await app.state.whatsapp.dispatcher.apply_status(update)
    assert (await _messages(db_session, clinic_id, conversation))[-1].delivery == "falha"


async def test_non_text_message_and_agent_crash(client, db_session, app_ctx, monkeypatch):
    app, clinic_id, _ = app_ctx
    app.state.llm = ScriptedProvider()
    audio = InboundMessage(channel=Channel.SIMULATOR, external_id="audio-1", from_phone=PHONE, contact_name=None,
                           type="unsupported", text=None, received_at=datetime.now(UTC))  # fmt: skip
    assert await app.state.whatsapp.dispatcher.dispatch(audio) is True
    assert await _replies(client) == [UNSUPPORTED_REPLY]
    assert app.state.llm.requests == []
    assert (await _conversation(db_session, clinic_id)).status == "ia"

    async def boom(*args, **kwargs):
        raise RuntimeError("falha inesperada")

    monkeypatch.setattr(agents, "reply_to_patient", boom)
    await client.post(SIM, json={"phone": PHONE, "text": "Oi"})
    assert (await _replies(client))[-1] == agents.FALLBACK_REPLY
    assert (await _conversation(db_session, clinic_id)).status == "aguardando"
