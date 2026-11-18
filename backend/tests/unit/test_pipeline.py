"""Testes unitários do pipeline handle_inbound."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.channels.base import InboundMessage
from app.services.conversations.pipeline import handle_inbound


def _make_msg(
    *,
    channel: str = "simulator",
    channel_account_id: str = "minha-clinica",
    external_id: str | None = None,
    from_phone: str = "+5511999990000",
    from_name: str | None = "Paciente Teste",
    text: str = "Olá",
) -> InboundMessage:
    return InboundMessage(
        channel=channel,
        channel_account_id=channel_account_id,
        external_id=external_id,
        from_phone=from_phone,
        from_name=from_name,
        text=text,
        received_at=datetime.now(UTC),
    )


def _make_clinic(clinic_id=None, settings=None):
    return SimpleNamespace(
        id=clinic_id or uuid4(),
        name="Clínica Teste",
        address="Rua X, 1",
        phone="+5511000000000",
        timezone="America/Sao_Paulo",
        slug="minha-clinica",
        whatsapp_phone_number_id=None,
        settings=settings or {},
    )


def _make_conv(clinic_id=None, patient_id=None, status="bot"):
    from app.models.conversation import ConversationStatus
    return SimpleNamespace(
        id=uuid4(),
        clinic_id=clinic_id or uuid4(),
        channel="simulator",
        contact_phone="+5511999990000",
        contact_name=None,
        status=ConversationStatus(status),
        last_message_at=datetime.now(UTC),
        patient_id=patient_id,
    )


@pytest.mark.asyncio
async def test_duplicate_message_ignored():
    """Mensagem com external_id duplicado não deve criar nada."""
    msg = _make_msg(external_id="ext-001")
    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    channel_adapter = AsyncMock()

    from app.models.conversation import Message
    dup_msg = MagicMock(spec=Message)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = dup_msg
    session.execute.return_value = mock_result

    await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    hub.publish.assert_not_called()
    agent.respond.assert_not_called()


@pytest.mark.asyncio
async def test_clinic_not_found_aborts():
    """Quando clínica não for encontrada, deve abortar sem erro."""
    msg = _make_msg()
    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    channel_adapter = AsyncMock()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    session.execute.return_value = mock_result

    with patch(
        "app.services.conversations.pipeline._resolve_clinic",
        new=AsyncMock(return_value=None),
    ):
        await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    hub.publish.assert_not_called()
    agent.respond.assert_not_called()


@pytest.mark.asyncio
async def test_new_conversation_created_and_hub_notified():
    """Nova conversa deve ser criada e evento publicado no hub."""
    clinic = _make_clinic()
    msg = _make_msg(channel_account_id=clinic.slug)
    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()

    from app.services.ai.port import AgentReply
    agent.respond = AsyncMock(return_value=AgentReply(text="Olá!", tool_calls=[]))

    channel_adapter = AsyncMock()
    channel_adapter.send = AsyncMock(return_value=(None, "sent"))

    settings = MagicMock()
    settings.agent_provider = "fake"

    # No existing message (no dup), new conversation (None)
    result_no_dup = MagicMock()
    result_no_dup.scalar_one_or_none.return_value = None

    conv_created = []

    async def fake_flush():
        if conv_created:
            return
        # Simulate flush assigning id on conv
        pass

    session.flush = AsyncMock(side_effect=fake_flush)

    with (
        patch(
            "app.services.conversations.pipeline._resolve_clinic",
            AsyncMock(return_value=clinic),
        ),
        patch(
            "app.repositories.conversation.conversation_repo.get_open_by_phone",
            AsyncMock(return_value=None),
        ),
        patch(
            "app.repositories.patient.patient_repo.get_by_phone",
            AsyncMock(return_value=None),
        ),
        patch("app.core.events.get_event_bus") as mock_bus_fn,
        patch("app.services.ai.tools.ALL_TOOLS", []),
        patch(
            "app.services.ai.tools.base.ToolRegistry",
            MagicMock(return_value=MagicMock()),
        ),
        patch("app.schemas.clinic.ClinicSettingsSchema.model_validate", return_value=MagicMock(
            min_booking_notice_hours=2,
            booking_window_days=30,
            min_cancel_notice_hours=2,
        )),
    ):
        mock_bus = AsyncMock()
        mock_bus.publish = AsyncMock()
        mock_bus_fn.return_value = mock_bus

        session.execute.return_value = result_no_dup
        session.add = MagicMock()

        await handle_inbound(msg, session, hub, agent, settings, channel_adapter)

    assert hub.publish.called


@pytest.mark.asyncio
async def test_waiting_human_status_skips_agent():
    """Conversa em WAITING_HUMAN não deve chamar o agente."""
    clinic = _make_clinic()
    conv = _make_conv(clinic_id=clinic.id, status="waiting_human")
    msg = _make_msg()

    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    channel_adapter = AsyncMock()
    channel_adapter.send = AsyncMock(return_value=(None, "sent"))

    no_dup_result = MagicMock()
    no_dup_result.scalar_one_or_none.return_value = None

    count_result = MagicMock()
    count_result.scalar_one.return_value = 0

    session.execute.side_effect = [no_dup_result, count_result]
    session.add = MagicMock()

    with (
        patch(
            "app.services.conversations.pipeline._resolve_clinic",
            AsyncMock(return_value=clinic),
        ),
        patch(
            "app.repositories.conversation.conversation_repo.get_open_by_phone",
            AsyncMock(return_value=conv),
        ),
        patch(
            "app.repositories.patient.patient_repo.get_by_phone",
            AsyncMock(return_value=None),
        ),
        patch("app.core.events.get_event_bus", return_value=AsyncMock()),
    ):
        await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    agent.respond.assert_not_called()


@pytest.mark.asyncio
async def test_human_status_skips_agent():
    """Conversa em HUMAN não deve chamar o agente."""
    clinic = _make_clinic()
    conv = _make_conv(clinic_id=clinic.id, status="human")
    msg = _make_msg()

    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    channel_adapter = AsyncMock()

    no_dup_result = MagicMock()
    no_dup_result.scalar_one_or_none.return_value = None
    session.execute.return_value = no_dup_result
    session.add = MagicMock()

    with (
        patch(
            "app.services.conversations.pipeline._resolve_clinic",
            AsyncMock(return_value=clinic),
        ),
        patch(
            "app.repositories.conversation.conversation_repo.get_open_by_phone",
            AsyncMock(return_value=conv),
        ),
        patch(
            "app.repositories.patient.patient_repo.get_by_phone",
            AsyncMock(return_value=None),
        ),
        patch("app.core.events.get_event_bus", return_value=AsyncMock()),
    ):
        await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    agent.respond.assert_not_called()


@pytest.mark.asyncio
async def test_agent_error_triggers_handoff():
    """Erro no agente deve enviar mensagem de fallback e solicitar handoff."""
    clinic = _make_clinic()
    conv = _make_conv(clinic_id=clinic.id)
    msg = _make_msg()

    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    agent.respond = AsyncMock(side_effect=RuntimeError("agente falhou"))
    channel_adapter = AsyncMock()
    channel_adapter.send = AsyncMock(return_value=(None, "sent"))

    no_dup = MagicMock()
    no_dup.scalar_one_or_none.return_value = None
    session.execute.return_value = no_dup
    session.add = MagicMock()

    with (
        patch(
            "app.services.conversations.pipeline._resolve_clinic",
            AsyncMock(return_value=clinic),
        ),
        patch(
            "app.repositories.conversation.conversation_repo.get_open_by_phone",
            AsyncMock(return_value=conv),
        ),
        patch(
            "app.repositories.patient.patient_repo.get_by_phone",
            AsyncMock(return_value=None),
        ),
        patch("app.core.events.get_event_bus", return_value=AsyncMock()),
        patch("app.schemas.clinic.ClinicSettingsSchema.model_validate", return_value=MagicMock(
            min_booking_notice_hours=2,
            booking_window_days=30,
            min_cancel_notice_hours=2,
        )),
        patch("app.services.ai.tools.ALL_TOOLS", []),
        patch("app.services.ai.tools.base.ToolRegistry", MagicMock(return_value=MagicMock())),
        patch(
            "app.services.conversations.handoff.request_handoff",
            new=AsyncMock(),
        ) as mock_handoff,
    ):
        await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    # Fallback message must be sent
    channel_adapter.send.assert_called()
    mock_handoff.assert_called_once()


@pytest.mark.asyncio
async def test_privacy_notice_sent_on_first_contact():
    """Aviso de privacidade deve ser enviado quando configurado e paciente sem envio anterior."""
    clinic = _make_clinic(settings={"privacy_notice_text": "Aviso LGPD."})
    msg = _make_msg()

    session = AsyncMock()
    hub = AsyncMock()
    agent = AsyncMock()
    from app.services.ai.port import AgentReply
    agent.respond = AsyncMock(return_value=AgentReply(text="Ok!", tool_calls=[]))
    channel_adapter = AsyncMock()
    channel_adapter.send = AsyncMock(return_value=(None, "sent"))

    no_dup = MagicMock()
    no_dup.scalar_one_or_none.return_value = None
    session.execute.return_value = no_dup
    session.add = MagicMock()

    with (
        patch(
            "app.services.conversations.pipeline._resolve_clinic",
            AsyncMock(return_value=clinic),
        ),
        patch(
            "app.repositories.conversation.conversation_repo.get_open_by_phone",
            AsyncMock(return_value=None),
        ),
        patch(
            "app.repositories.patient.patient_repo.get_by_phone",
            AsyncMock(return_value=None),
        ),
        patch("app.core.events.get_event_bus", return_value=AsyncMock()),
        patch("app.schemas.clinic.ClinicSettingsSchema.model_validate", return_value=MagicMock(
            min_booking_notice_hours=2,
            booking_window_days=30,
            min_cancel_notice_hours=2,
        )),
        patch("app.services.ai.tools.ALL_TOOLS", []),
        patch("app.services.ai.tools.base.ToolRegistry", MagicMock(return_value=MagicMock())),
    ):
        await handle_inbound(msg, session, hub, agent, MagicMock(), channel_adapter)

    # send() called at least once for the privacy notice
    assert channel_adapter.send.call_count >= 1
    first_call_text = channel_adapter.send.call_args_list[0][0][1]
    assert "LGPD" in first_call_text
