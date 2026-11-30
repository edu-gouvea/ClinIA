"""Services usados pelo canal e pelo agente de IA, tempo real e concorrência real no PostgreSQL."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.testclient import TestClient

from app.core.database import enter_clinic
from app.core.errors import AppError, ConflictError, ForbiddenError, InvalidStateError
from app.core.security import create_token
from app.main import create_app
from app.models import CalendarEntry, Clinic, Conversation, Message, Patient, User
from app.seed import seed_demo, stable_id
from app.services.context import ClinicContext
from app.services.conversations import service as conversations
from app.services.realtime.hub import RealtimeHub
from app.services.scheduling import appointments

pytestmark = pytest.mark.integration


@pytest.fixture
async def ctx(db_session):
    clinic_id = await seed_demo(db_session)
    await enter_clinic(db_session, clinic_id)
    clinic = await db_session.get(Clinic, clinic_id)
    return ClinicContext(session=db_session, clinic=clinic)


async def _patient(ctx) -> Patient:
    return await ctx.session.scalar(select(Patient).where(Patient.clinic_id == ctx.clinic_id).limit(1))


# ── canal e agente ───────────────────────────────────────────────────────────


async def test_receive_reopens_closed_conversation_in_new_session(ctx):
    patient = Patient(clinic_id=ctx.clinic_id, id=uuid.uuid4(), name="Novo Contato", phone="81900001111")
    ctx.session.add(patient)
    await ctx.session.flush()
    args = {"channel": "whatsapp", "contact_phone": "5581900001111"}

    conversation, first, message = await conversations.receive(ctx, patient, "Oi", external_id="wamid.1", **args)
    assert conversation.status == "ia" and message.author == "paciente"
    _, same, _ = await conversations.receive(ctx, patient, "Tudo bem?", **args)
    assert same.id == first.id

    reply = await conversations.ai_reply(ctx, conversation.id, "Vou chamar a recepção.", handoff="Pedido de humano")
    assert reply.author == "ia" and conversation.status == "aguardando"
    with pytest.raises(InvalidStateError):
        await conversations.ai_reply(ctx, conversation.id, "De novo")

    attendant = await ctx.session.get(User, stable_id("user-rafael")) or await ctx.session.scalar(
        select(User).where(User.clinic_id == ctx.clinic_id, User.role == "attendant").limit(1)
    )
    human = ClinicContext(session=ctx.session, clinic=ctx.clinic, actor=attendant)
    await conversations.claim(human, conversation.id)
    await conversations.close(human, conversation.id)
    assert conversation.status == "encerrada"

    _, reopened, _ = await conversations.receive(ctx, patient, "Voltei", **args)
    assert reopened.id != first.id and conversation.status == "ia" and conversation.assignee_id is None
    assert first.closed_at is not None


async def test_delivery_reports_are_idempotent_and_late_reports_do_not_undo(ctx):
    attendant = await ctx.session.scalar(
        select(User).where(User.clinic_id == ctx.clinic_id, User.role == "attendant").limit(1)
    )
    human = ClinicContext(session=ctx.session, clinic=ctx.clinic, actor=attendant)
    waiting = await ctx.session.scalar(
        select(Conversation).where(Conversation.clinic_id == ctx.clinic_id, Conversation.status == "aguardando")
    )
    await conversations.claim(human, waiting.id)
    message, should_send = await conversations.send(human, waiting.id, "Olá", "k1")
    assert should_send and message.delivery == "pendente"

    await conversations.record_delivery(human, message, "falha")
    await conversations.record_delivery(human, message, "enviada")  # relatório tardio: não desfaz a falha
    assert message.delivery == "falha"

    retried, should_send = await conversations.send(human, waiting.id, "Olá", "k1")
    assert retried.id == message.id and should_send and retried.attempts == 2 and retried.delivery == "pendente"
    await conversations.record_delivery(human, retried, "enviada", external_id="wamid.out")
    await conversations.record_delivery(human, retried, "enviada")
    assert retried.delivery == "enviada" and retried.external_id == "wamid.out"
    _, should_send = await conversations.send(human, waiting.id, "Olá", "k1")
    assert not should_send
    count = len(list(await ctx.session.scalars(select(Message).where(Message.idempotency_key == "k1"))))
    assert count == 1


async def test_upcoming_for_patient_lists_only_open_future(ctx):
    patient = await _patient(ctx)
    rows = await appointments.upcoming_for_patient(ctx, patient.id)
    assert all(row.status in appointments.OPEN and row.starts_at >= ctx.now - timedelta(hours=1) for row in rows)


# ── tempo real ───────────────────────────────────────────────────────────────


async def test_hub_delivers_only_to_the_same_clinic():
    hub = RealtimeHub()
    one, other = uuid.uuid4(), uuid.uuid4()
    mine, theirs = hub.subscribe(one), hub.subscribe(other)
    hub.publish(one, {"conversation", "appointment"})
    hub.publish(one, set())
    assert mine.get_nowait() == {"type": "changed", "topics": ["appointment", "conversation"]}
    assert mine.empty() and theirs.empty()
    hub.unsubscribe(one, mine)
    assert hub.count(one) == 0 and hub.count(other) == 1


def test_websocket_requires_token_and_receives_changes(test_settings):
    app = create_app(test_settings)
    clinic_id, user_id = uuid.uuid4(), uuid.uuid4()
    token = create_token(test_settings, "access", user_id, clinic_id)
    refresh = create_token(test_settings, "refresh", user_id, clinic_id)
    with TestClient(app) as client:
        for bad in ("lixo", refresh):
            with client.websocket_connect("/api/v1/ws/events") as socket:
                socket.send_json({"type": "auth", "token": bad})
                assert socket.receive()["code"] == 4401
        with client.websocket_connect("/api/v1/ws/events") as socket:
            socket.send_json({"type": "auth", "token": token})
            assert socket.receive_json() == {"type": "ready"}
            app.state.realtime.publish(uuid.uuid4(), {"patient"})  # outra clínica: não chega
            app.state.realtime.publish(clinic_id, {"appointment"})
            assert socket.receive_json() == {"type": "changed", "topics": ["appointment"]}
        assert app.state.realtime.count(clinic_id) == 0


async def test_api_publishes_changes_after_commit(client, db_session):
    await seed_demo(db_session)
    login = await client.post(
        "/api/v1/auth/login", json={"email": "rafael@florescer.example", "password": "clinia-demo"}
    )
    headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
    hub = client._transport.app.state.realtime
    queue = hub.subscribe(stable_id("clinic"))
    created = await client.post(
        "/api/v1/patients", json={"name": "Tempo Real", "phone": "81933334444"}, headers=headers
    )
    assert created.status_code == 201
    assert queue.get_nowait() == {"type": "changed", "topics": ["patient"]}
    await client.post("/api/v1/patients", json={"name": "X", "phone": "1"}, headers=headers)
    assert queue.empty()  # erro não publica


# ── concorrência: transações reais em conexões separadas ─────────────────────


@pytest.fixture
async def committed_clinic(db_engine):
    """Clínica mínima confirmada no banco (os testes concorrentes não podem compartilhar transação)."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    clinic_id = uuid.uuid4()
    ids = {name: uuid.uuid4() for name in ("u1", "u2", "p1", "p2", "pro", "spec", "conv", "sess")}
    statements = [
        ("INSERT INTO clinia.clinics (id, name, slug, timezone) VALUES (:c, 'Concorrência', :slug, 'America/Recife')",
         {"slug": f"conc-{clinic_id.hex[:8]}"}),
        ("INSERT INTO clinia.users (clinic_id, id, name, email, role) VALUES (:c, :u1, 'Um', :e1, 'attendant'),"
         " (:c, :u2, 'Dois', :e2, 'attendant')",
         {"u1": ids["u1"], "u2": ids["u2"], "e1": f"um-{clinic_id.hex[:6]}@x.example",
          "e2": f"dois-{clinic_id.hex[:6]}@x.example"}),
        ("INSERT INTO clinia.patients (clinic_id, id, name, phone) VALUES (:c, :p1, 'A', '81911110001'),"
         " (:c, :p2, 'B', '81911110002')", {"p1": ids["p1"], "p2": ids["p2"]}),
        ("INSERT INTO clinia.professionals (clinic_id, id, name) VALUES (:c, :pro, 'Dra.')", {"pro": ids["pro"]}),
        ("INSERT INTO clinia.specialties (clinic_id, id, name) VALUES (:c, :spec, 'Clínica Geral')",
         {"spec": ids["spec"]}),
        ("INSERT INTO clinia.professional_specialties (clinic_id, professional_id, specialty_id)"
         " VALUES (:c, :pro, :spec)", {"pro": ids["pro"], "spec": ids["spec"]}),
        ("INSERT INTO clinia.clinic_hours (clinic_id, weekday, starts_at, ends_at)"
         " SELECT :c, d, '00:00', '23:59' FROM generate_series(0, 6) d", {}),
        ("INSERT INTO clinia.professional_availability (clinic_id, professional_id, weekday, starts_at, ends_at)"
         " SELECT :c, :pro, d, '00:00', '23:59' FROM generate_series(0, 6) d", {"pro": ids["pro"]}),
        ("INSERT INTO clinia.conversations (clinic_id, id, patient_id, status) VALUES (:c, :conv, :p1, 'aguardando')",
         {"conv": ids["conv"], "p1": ids["p1"]}),
        ("INSERT INTO clinia.conversation_sessions (clinic_id, id, conversation_id) VALUES (:c, :sess, :conv)",
         {"sess": ids["sess"], "conv": ids["conv"]}),
    ]  # fmt: skip
    async with factory() as session, session.begin():
        await session.execute(text("SELECT set_config('clinia.clinic_id', :c, true)"), {"c": str(clinic_id)})
        for sql, params in statements:
            await session.execute(text(sql), {"c": clinic_id, **params})
    yield factory, clinic_id, ids
    async with factory() as session, session.begin():
        await session.execute(text("SELECT set_config('clinia.clinic_id', :c, true)"), {"c": str(clinic_id)})
        await session.execute(text("ALTER TABLE clinia.audit_events DISABLE TRIGGER USER"))
        for table in (
            "audit_events", "human_handoffs", "messages", "conversation_sessions", "conversations",
            "calendar_entries", "availability_snapshots", "professional_availability", "clinic_hours",
            "professional_specialties", "specialties", "professionals", "patients", "users",
        ):  # fmt: skip
            await session.execute(text(f"DELETE FROM clinia.{table} WHERE clinic_id = :c"), {"c": clinic_id})
        await session.execute(text("DELETE FROM clinia.clinics WHERE id = :c"), {"c": clinic_id})
        await session.execute(text("ALTER TABLE clinia.audit_events ENABLE TRIGGER USER"))


async def _run(factory, clinic_id, actor_id, operation):
    """Uma requisição: transação própria, restrita à clínica, com commit ao final."""
    try:
        async with factory() as session, session.begin():
            await enter_clinic(session, clinic_id)
            clinic = await session.get(Clinic, clinic_id)
            actor = await session.get(User, actor_id) if actor_id else None
            return await operation(ClinicContext(session=session, clinic=clinic, actor=actor))
    except AppError as error:
        return error
    except Exception as error:  # noqa: BLE001 — erro de banco: convertido como faria a API
        from sqlalchemy.exc import DBAPIError

        from app.core.errors import from_database_error

        if isinstance(error, DBAPIError):
            return from_database_error(error)
        raise


async def test_two_attendants_claiming_at_once_only_one_wins(committed_clinic):
    factory, clinic_id, ids = committed_clinic

    async def claim(ctx):
        return await conversations.claim(ctx, ids["conv"])

    results = await asyncio.gather(
        _run(factory, clinic_id, ids["u1"], claim), _run(factory, clinic_id, ids["u2"], claim)
    )
    winners = [r for r in results if isinstance(r, Conversation)]
    losers = [r for r in results if isinstance(r, ForbiddenError)]
    assert len(winners) == 1 and len(losers) == 1
    assert winners[0].status == "humano" and winners[0].assignee_id in (ids["u1"], ids["u2"])


async def test_concurrent_bookings_of_the_same_slot_only_one_wins(committed_clinic):
    factory, clinic_id, ids = committed_clinic
    day = (datetime.now(UTC) + timedelta(days=3)).date()

    def booking(patient):
        data = appointments.AppointmentInput(ids[patient], ids["pro"], "Clínica Geral", day, 10 * 60, 30)

        async def operation(ctx):
            return await appointments.create_appointment(ctx, data)

        return operation

    results = await asyncio.gather(
        *[_run(factory, clinic_id, ids["u1"], booking(patient)) for patient in ("p1", "p2", "p1", "p2")]
    )
    created = [r for r in results if isinstance(r, CalendarEntry)]
    assert len(created) == 1
    assert all(isinstance(r, ConflictError) for r in results if r not in created), results
