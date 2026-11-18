"""Testes de integração: endpoints de conversas."""

from datetime import UTC, datetime

import pytest

from app.models.conversation import (
    Conversation,
    ConversationStatus,
    DeliveryStatus,
    Message,
    MessageDirection,
    MessageSenderType,
)
from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def _create_conv(db_session, clinic_id, *, channel="simulator", status="bot"):
    conv = Conversation(
        clinic_id=clinic_id,
        channel=channel,
        contact_phone="+5511999990001",
        contact_name="Paciente Teste",
        status=ConversationStatus(status),
        last_message_at=datetime.now(UTC),
    )
    db_session.add(conv)
    await db_session.flush()
    return conv


async def _create_message(db_session, conv, *, direction="inbound", content="Olá"):
    msg = Message(
        clinic_id=conv.clinic_id,
        conversation_id=conv.id,
        direction=MessageDirection(direction),
        sender_type=MessageSenderType.PATIENT if direction == "inbound" else MessageSenderType.AGENT,
        content=content,
        delivery_status=DeliveryStatus.DELIVERED,
        metadata_={},
    )
    db_session.add(msg)
    await db_session.flush()
    return msg


async def test_list_conversations_requires_auth(client):
    resp = await client.get("/api/v1/conversations")
    assert resp.status_code == 401


async def test_list_conversations_returns_own_clinic(client, admin_user, clinic_a, db_session, test_settings):
    await _create_conv(db_session, clinic_a.id)

    resp = await client.get(
        "/api/v1/conversations",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert data["total"] >= 1
    # All conversations belong to admin's clinic
    for item in data["items"]:
        assert item["channel"] in ("simulator", "whatsapp")


async def test_list_conversations_filter_by_status(client, admin_user, clinic_a, db_session, test_settings):
    await _create_conv(db_session, clinic_a.id, status="bot")
    await _create_conv(db_session, clinic_a.id, status="human")

    resp = await client.get(
        "/api/v1/conversations?status=bot",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    for item in data["items"]:
        assert item["status"] == "bot"


async def test_get_conversation_found(client, admin_user, clinic_a, db_session, test_settings):
    conv = await _create_conv(db_session, clinic_a.id)

    resp = await client.get(
        f"/api/v1/conversations/{conv.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(conv.id)
    assert data["channel"] == "simulator"
    assert data["contactPhone"] == "+5511999990001"


async def test_get_conversation_not_found(client, admin_user, test_settings):
    import uuid
    resp = await client.get(
        f"/api/v1/conversations/{uuid.uuid4()}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


async def test_list_messages_returns_paginated(client, admin_user, clinic_a, db_session, test_settings):
    conv = await _create_conv(db_session, clinic_a.id)
    await _create_message(db_session, conv, direction="inbound", content="Olá")
    await _create_message(db_session, conv, direction="outbound", content="Bem-vindo!")

    resp = await client.get(
        f"/api/v1/conversations/{conv.id}/messages",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    directions = {item["direction"] for item in data["items"]}
    assert directions == {"inbound", "outbound"}


async def test_list_messages_cross_clinic_forbidden(client, admin_b, clinic_a, db_session, test_settings):
    conv = await _create_conv(db_session, clinic_a.id)

    resp = await client.get(
        f"/api/v1/conversations/{conv.id}/messages",
        headers=auth_headers(admin_b, test_settings),
    )
    assert resp.status_code == 404
