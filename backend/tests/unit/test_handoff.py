"""Testes unitários do serviço de atendimento humano."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.errors import ConflictError, ForbiddenError
from app.models.user import UserRole


def _make_conv(status="waiting_human", assigned_user_id=None):
    conv = MagicMock()
    conv.id = uuid.uuid4()
    conv.clinic_id = uuid.uuid4()
    conv.channel = "simulator"
    conv.status = status
    conv.assigned_user_id = assigned_user_id
    conv.contact_phone = "+5581900000001"
    conv.last_message_at = datetime.now(UTC)
    return conv


def _mock_session():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    result.scalars.return_value.all.return_value = []
    session.execute.return_value = result
    return session


@pytest.mark.asyncio
async def test_assign_waiting_human_ok():
    """Conversa em waiting_human é assumida com sucesso."""
    from app.services.conversations.service import assign_conversation

    conv = _make_conv(status="waiting_human")
    actor_id = uuid.uuid4()

    with (
        patch("app.services.conversations.service.conversation_repo") as mock_repo,
        patch("app.core.events.get_event_bus") as mock_bus_fn,
        patch("app.services.audit.record", new_callable=AsyncMock),
    ):
        mock_repo.get = AsyncMock(return_value=conv)
        mock_bus = MagicMock()
        mock_bus.publish = AsyncMock()
        mock_bus_fn.return_value = mock_bus

        await assign_conversation(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            assign_to_user_id=actor_id,
            actor_user_id=actor_id,
            actor_role=UserRole.ATTENDANT,
            hub=AsyncMock(),
        )

    assert conv.status == "human"
    assert conv.assigned_user_id == actor_id


@pytest.mark.asyncio
async def test_assign_already_assigned_409():
    """Conversa já assumida por outro atendente → ConflictError."""
    from app.services.conversations.service import assign_conversation

    other_user = uuid.uuid4()
    conv = _make_conv(status="human", assigned_user_id=other_user)
    actor_id = uuid.uuid4()

    with patch("app.services.conversations.service.conversation_repo") as mock_repo:
        mock_repo.get = AsyncMock(return_value=conv)

        with pytest.raises(ConflictError, match="já assumida"):
            await assign_conversation(
                _mock_session(),
                conversation_id=conv.id,
                clinic_id=conv.clinic_id,
                assign_to_user_id=actor_id,
                actor_user_id=actor_id,
                actor_role=UserRole.ATTENDANT,
                hub=AsyncMock(),
            )


@pytest.mark.asyncio
async def test_assign_attendant_cannot_assign_to_other():
    """Attendant tentando atribuir a outro usuário → ForbiddenError."""
    from app.services.conversations.service import assign_conversation

    conv = _make_conv(status="waiting_human")
    actor_id = uuid.uuid4()
    other_id = uuid.uuid4()

    with pytest.raises(ForbiddenError, match="si mesmo"):
        await assign_conversation(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            assign_to_user_id=other_id,
            actor_user_id=actor_id,
            actor_role=UserRole.ATTENDANT,
            hub=AsyncMock(),
        )


@pytest.mark.asyncio
async def test_assign_admin_can_assign_to_another():
    """Admin pode atribuir conversa a outro atendente."""
    from app.services.conversations.service import assign_conversation

    conv = _make_conv(status="waiting_human")
    actor_id = uuid.uuid4()
    target_id = uuid.uuid4()

    with (
        patch("app.services.conversations.service.conversation_repo") as mock_repo,
        patch("app.core.events.get_event_bus") as mock_bus_fn,
        patch("app.services.audit.record", new_callable=AsyncMock),
    ):
        mock_repo.get = AsyncMock(return_value=conv)
        mock_bus = MagicMock()
        mock_bus.publish = AsyncMock()
        mock_bus_fn.return_value = mock_bus

        await assign_conversation(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            assign_to_user_id=target_id,
            actor_user_id=actor_id,
            actor_role=UserRole.ADMIN,
            hub=AsyncMock(),
        )

    assert conv.assigned_user_id == target_id


@pytest.mark.asyncio
async def test_send_message_not_assignee_raises():
    """Atendente que não é o responsável não pode enviar mensagem → ForbiddenError."""
    from app.services.conversations.service import send_attendant_message

    assigned = uuid.uuid4()
    conv = _make_conv(status="human", assigned_user_id=assigned)
    other = uuid.uuid4()

    with patch("app.services.conversations.service.conversation_repo") as mock_repo:
        mock_repo.get = AsyncMock(return_value=conv)

        with pytest.raises(ForbiddenError, match="responsável"):
            await send_attendant_message(
                _mock_session(),
                conversation_id=conv.id,
                clinic_id=conv.clinic_id,
                actor_user_id=other,
                actor_role=UserRole.ATTENDANT,
                text="Olá",
                hub=AsyncMock(),
                channel_adapter=AsyncMock(),
            )


@pytest.mark.asyncio
async def test_send_message_admin_can_always_send():
    """Admin pode enviar mensagem mesmo sem ser o assignee."""
    from app.services.conversations.service import send_attendant_message

    assigned = uuid.uuid4()
    conv = _make_conv(status="human", assigned_user_id=assigned)
    admin_id = uuid.uuid4()

    mock_channel = AsyncMock()
    mock_channel.send = AsyncMock(return_value=("ext-id", "delivered"))

    with (
        patch("app.services.conversations.service.conversation_repo") as mock_repo,
        patch("app.services.audit.record", new_callable=AsyncMock),
    ):
        mock_repo.get = AsyncMock(return_value=conv)

        msg = await send_attendant_message(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            actor_user_id=admin_id,
            actor_role=UserRole.ADMIN,
            text="Mensagem do admin",
            hub=AsyncMock(),
            channel_adapter=mock_channel,
        )

    assert msg is not None
    mock_channel.send.assert_called_once()


@pytest.mark.asyncio
async def test_release_transitions_to_bot():
    """human → bot; assigned_user_id limpo."""
    from app.services.conversations.service import release_conversation

    conv = _make_conv(status="human", assigned_user_id=uuid.uuid4())
    mock_channel = AsyncMock()
    mock_channel.send = AsyncMock(return_value=(None, "delivered"))

    with (
        patch("app.services.conversations.service.conversation_repo") as mock_repo,
        patch("app.core.events.get_event_bus") as mock_bus_fn,
        patch("app.services.audit.record", new_callable=AsyncMock),
    ):
        mock_repo.get = AsyncMock(return_value=conv)
        mock_bus = MagicMock()
        mock_bus.publish = AsyncMock()
        mock_bus_fn.return_value = mock_bus

        await release_conversation(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            actor_user_id=uuid.uuid4(),
            hub=AsyncMock(),
            channel_adapter=mock_channel,
        )

    assert conv.status == "bot"
    assert conv.assigned_user_id is None


@pytest.mark.asyncio
async def test_release_non_human_409():
    """Conversa em bot não pode ser devolvida ao bot → ConflictError."""
    from app.services.conversations.service import release_conversation

    conv = _make_conv(status="bot")

    with patch("app.services.conversations.service.conversation_repo") as mock_repo:
        mock_repo.get = AsyncMock(return_value=conv)

        with pytest.raises(ConflictError):
            await release_conversation(
                _mock_session(),
                conversation_id=conv.id,
                clinic_id=conv.clinic_id,
                actor_user_id=uuid.uuid4(),
                hub=AsyncMock(),
                channel_adapter=AsyncMock(),
            )


@pytest.mark.asyncio
async def test_close_conversation_ok():
    """Conversa em waiting_human é encerrada com sucesso."""
    from app.services.conversations.service import close_conversation

    conv = _make_conv(status="waiting_human")

    with (
        patch("app.services.conversations.service.conversation_repo") as mock_repo,
        patch("app.core.events.get_event_bus") as mock_bus_fn,
        patch("app.services.audit.record", new_callable=AsyncMock),
    ):
        mock_repo.get = AsyncMock(return_value=conv)
        mock_bus = MagicMock()
        mock_bus.publish = AsyncMock()
        mock_bus_fn.return_value = mock_bus

        await close_conversation(
            _mock_session(),
            conversation_id=conv.id,
            clinic_id=conv.clinic_id,
            actor_user_id=uuid.uuid4(),
            hub=AsyncMock(),
        )

    assert conv.status == "closed"


@pytest.mark.asyncio
async def test_close_already_closed_409():
    """Conversa já encerrada → ConflictError."""
    from app.services.conversations.service import close_conversation

    conv = _make_conv(status="closed")

    with patch("app.services.conversations.service.conversation_repo") as mock_repo:
        mock_repo.get = AsyncMock(return_value=conv)

        with pytest.raises(ConflictError, match="encerrada"):
            await close_conversation(
                _mock_session(),
                conversation_id=conv.id,
                clinic_id=conv.clinic_id,
                actor_user_id=uuid.uuid4(),
                hub=AsyncMock(),
            )
