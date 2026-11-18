"""Testes de integração: atendimento humano e handoff."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest

from app.models.conversation import (
    Conversation,
    ConversationStatus,
    HumanHandoff,
    Message,
)
from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def _create_waiting_conv(db_session, clinic_id):
    conv = Conversation(
        clinic_id=clinic_id,
        channel="simulator",
        contact_phone=f"+5511{datetime.now(UTC).microsecond:09d}"[:14],
        status=ConversationStatus.WAITING_HUMAN,
        last_message_at=datetime.now(UTC),
    )
    db_session.add(conv)
    await db_session.flush()

    handoff = HumanHandoff(
        clinic_id=clinic_id,
        conversation_id=conv.id,
        reason="Teste",
        requested_by="agent",
        requested_at=datetime.now(UTC),
    )
    db_session.add(handoff)
    await db_session.flush()
    return conv, handoff


async def test_assign_non_existent_conversation_404(
    client, admin_user, test_settings
):
    """Assumir conversa inexistente retorna 404."""
    import uuid
    resp = await client.post(
        f"/api/v1/conversations/{uuid.uuid4()}/assign",
        json={},
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


async def test_list_handoffs_empty(client, admin_user, test_settings):
    """Lista de handoffs retorna 200 mesmo vazia."""
    resp = await client.get(
        "/api/v1/handoffs",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert isinstance(data["items"], list)


async def test_list_handoffs_open(
    client, admin_user, clinic_a, db_session, test_settings
):
    """Handoff pendente aparece na fila com waitSeconds."""
    conv, handoff = await _create_waiting_conv(db_session, clinic_a.id)

    resp = await client.get(
        "/api/v1/handoffs?status=open",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    item = next((i for i in data["items"] if i["conversationId"] == str(conv.id)), None)
    assert item is not None
    assert item["waitSeconds"] is not None
    assert item["waitSeconds"] >= 0


async def test_assign_conversation(
    client, admin_user, clinic_a, db_session, test_settings
):
    """POST /assign muda status para human."""

    conv, _ = await _create_waiting_conv(db_session, clinic_a.id)

    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/assign",
        json={},
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204

    await db_session.refresh(conv)
    assert conv.status == ConversationStatus.HUMAN
    assert conv.assigned_user_id == admin_user.id


async def test_two_attendants_sequential_assign_409(
    client, admin_user, attendant_user, clinic_a, db_session, test_settings
):
    """Segundo atendente tentando assumir conversa já atribuída → 409."""
    conv, _ = await _create_waiting_conv(db_session, clinic_a.id)

    # Primeiro assume
    resp1 = await client.post(
        f"/api/v1/conversations/{conv.id}/assign",
        json={},
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp1.status_code == 204

    # Segundo tenta assumir (attendant != admin_user)
    resp2 = await client.post(
        f"/api/v1/conversations/{conv.id}/assign",
        json={},
        headers=auth_headers(attendant_user, test_settings),
    )
    assert resp2.status_code == 409


async def test_send_message_requires_assignee(
    client, admin_user, attendant_user, clinic_a, db_session, test_settings
):
    """Atendente não-assignee tenta enviar mensagem → 403."""
    conv, _ = await _create_waiting_conv(db_session, clinic_a.id)

    # Admin assume
    await client.post(
        f"/api/v1/conversations/{conv.id}/assign",
        json={},
        headers=auth_headers(admin_user, test_settings),
    )

    # Attendant (diferente) tenta enviar
    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/messages",
        json={"content": "Olá"},
        headers=auth_headers(attendant_user, test_settings),
    )
    assert resp.status_code == 403


async def test_close_conversation(
    client, admin_user, clinic_a, db_session, test_settings
):
    """POST /close encerra a conversa."""
    conv, _ = await _create_waiting_conv(db_session, clinic_a.id)

    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/close",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204

    await db_session.refresh(conv)
    assert conv.status == ConversationStatus.CLOSED
    assert conv.closed_at is not None


async def test_full_handoff_flow(
    client, admin_user, clinic_a, db_session, test_settings
):
    """Fluxo completo: assign → send → release → bot."""
    conv, _ = await _create_waiting_conv(db_session, clinic_a.id)

    # Assign
    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/assign",
        json={},
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204

    await db_session.refresh(conv)
    assert conv.status == ConversationStatus.HUMAN

    # Send message
    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/messages",
        json={"content": "Olá, posso ajudar?"},
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 201
    msg_data = resp.json()
    assert msg_data["senderType"] == "attendant"

    # Release
    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/release",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204

    await db_session.refresh(conv)
    assert conv.status == ConversationStatus.BOT
    assert conv.assigned_user_id is None


async def test_appointment_confirmed_notification(
    client, admin_user, clinic_a, db_session, test_settings
):
    """appointment.confirmed cria mensagem de notificação na conversa aberta."""
    from sqlalchemy import select

    from app.models.patient import Patient
    from app.services.channels.base import get_channel, register_channel
    from app.services.channels.simulator import SimulatorChannel
    from app.services.conversations.notifications import _notify
    from app.services.realtime.hub import RealtimeHub

    hub = RealtimeHub()
    sim_channel = SimulatorChannel(hub)
    register_channel(sim_channel)

    patient = Patient(
        clinic_id=clinic_a.id,
        name="Notif Teste",
        phone="+5581977770099",
    )
    db_session.add(patient)
    await db_session.flush()

    conv = Conversation(
        clinic_id=clinic_a.id,
        channel="simulator",
        contact_phone=patient.phone,
        patient_id=patient.id,
        status=ConversationStatus.BOT,
        last_message_at=datetime.now(UTC),
    )
    db_session.add(conv)
    await db_session.flush()

    @asynccontextmanager
    async def _fake_factory():
        yield db_session

    await _notify(
        _fake_factory,
        hub,
        get_channel,
        {
            "patient_id": str(patient.id),
            "clinic_id": str(clinic_a.id),
            "professional_name": "Dra. Clara",
            "starts_at": "2026-11-20T10:00:00+00:00",
            "clinic_timezone": "America/Sao_Paulo",
            "clinic_address": "Rua das Acácias, 120",
        },
        event_type="confirmed",
    )

    result = await db_session.execute(
        select(Message).where(Message.conversation_id == conv.id)
    )
    messages = result.scalars().all()
    assert any("confirmada" in m.content for m in messages)
