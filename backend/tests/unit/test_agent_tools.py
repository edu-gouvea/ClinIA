"""Testes unitários das ferramentas do agente (mocks de banco)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.ai.tools.base import ToolRegistry, ToolScope
from app.services.ai.tools.clinic_tools import (
    CheckInsuranceTool,
    GetClinicInfoTool,
    ListInsurancesTool,
    ListProfessionalsTool,
    ListSpecialtiesTool,
)
from app.services.ai.tools.knowledge_tool import SearchKnowledgeTool
from app.services.ai.tools.patient_tools import RegisterPatientTool


def _make_scope(**overrides) -> ToolScope:
    clinic_id = uuid.uuid4()
    return ToolScope(
        clinic_id=overrides.get("clinic_id", clinic_id),
        clinic_timezone=overrides.get("clinic_timezone", "America/Sao_Paulo"),
        conversation_id=overrides.get("conversation_id", uuid.uuid4()),
        contact_phone=overrides.get("contact_phone", "+5511999990000"),
        min_booking_notice_hours=overrides.get("min_booking_notice_hours", 2),
        booking_window_days=overrides.get("booking_window_days", 30),
        min_cancel_notice_hours=overrides.get("min_cancel_notice_hours", 24),
        patient_id=overrides.get("patient_id"),
    )


def _make_registry(tools, scope, session) -> ToolRegistry:
    return ToolRegistry(tools=tools, scope=scope, session=session)


# ── GetClinicInfoTool ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_clinic_info_success():
    scope = _make_scope()
    session = AsyncMock()
    clinic = SimpleNamespace(
        name="Clínica Teste",
        address="Rua A, 123",
        phone="+551133334444",
        timezone="America/Sao_Paulo",
        settings={"min_booking_notice_hours": 2},
    )
    session.get = AsyncMock(return_value=clinic)

    tool = GetClinicInfoTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("get_clinic_info", {})

    assert result["ok"] is True
    assert result["data"]["name"] == "Clínica Teste"
    assert result["data"]["address"] == "Rua A, 123"


@pytest.mark.asyncio
async def test_get_clinic_info_not_found():
    scope = _make_scope()
    session = AsyncMock()
    session.get = AsyncMock(return_value=None)

    tool = GetClinicInfoTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("get_clinic_info", {})

    assert result["ok"] is False
    assert result["error"]["code"] == "TOOL_ERROR"


# ── ListSpecialtiesTool ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_specialties_success():
    scope = _make_scope()
    session = AsyncMock()
    spec = SimpleNamespace(id=uuid.uuid4(), name="Cardiologia")
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [spec]
    session.execute = AsyncMock(return_value=mock_result)

    tool = ListSpecialtiesTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("list_specialties", {})

    assert result["ok"] is True
    assert len(result["data"]["specialties"]) == 1
    assert result["data"]["specialties"][0]["name"] == "Cardiologia"


# ── ListProfessionalsTool ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_professionals_no_filter():
    scope = _make_scope()
    session = AsyncMock()
    prof = SimpleNamespace(
        id=uuid.uuid4(),
        name="Dr. João",
        appointment_duration_minutes=30,
        specialties=[],
    )
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [prof]
    session.execute = AsyncMock(return_value=mock_result)

    tool = ListProfessionalsTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("list_professionals", {})

    assert result["ok"] is True
    assert result["data"]["professionals"][0]["name"] == "Dr. João"


# ── ListInsurancesTool ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_insurances_empty():
    scope = _make_scope()
    session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=mock_result)

    tool = ListInsurancesTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("list_insurances", {})

    assert result["ok"] is True
    assert result["data"]["insurances"] == []


# ── CheckInsuranceTool ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_check_insurance_accent_insensitive():
    scope = _make_scope()
    session = AsyncMock()
    ins = SimpleNamespace(id=uuid.uuid4(), name="Unimed")
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [ins]
    session.execute = AsyncMock(return_value=mock_result)

    tool = CheckInsuranceTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("check_insurance", {"name": "unimed"})

    assert result["ok"] is True
    assert result["data"]["accepted"] is True
    assert len(result["data"]["matches"]) == 1


@pytest.mark.asyncio
async def test_check_insurance_not_found():
    scope = _make_scope()
    session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=mock_result)

    tool = CheckInsuranceTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute("check_insurance", {"name": "Sulamerica"})

    assert result["ok"] is True
    assert result["data"]["accepted"] is False


# ── SearchKnowledgeTool ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_search_knowledge_returns_results():
    scope = _make_scope()
    session = AsyncMock()
    doc = MagicMock(title="Preparo para colonoscopia", category="procedimentos", content="X" * 100)

    with patch(
        "app.services.ai.tools.knowledge_tool.knowledge_repo.search",
        new=AsyncMock(return_value=[doc]),
    ):
        tool = SearchKnowledgeTool()
        registry = _make_registry([tool], scope, session)
        result = await registry.execute("search_knowledge", {"query": "colonoscopia"})

    assert result["ok"] is True
    assert len(result["data"]["results"]) == 1
    assert result["data"]["results"][0]["title"] == "Preparo para colonoscopia"


# ── RegisterPatientTool ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_register_patient_creates_new():
    scope = _make_scope()
    session = AsyncMock()
    new_patient = MagicMock(id=uuid.uuid4())

    with (
        patch(
            "app.services.ai.tools.patient_tools.patient_repo.get_by_phone",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.services.ai.tools.patient_tools.patient_repo.create",
            new=AsyncMock(return_value=new_patient),
        ),
    ):
        session.get = AsyncMock(return_value=None)  # Conversation not found is fine here
        tool = RegisterPatientTool()
        registry = _make_registry([tool], scope, session)
        result = await registry.execute("register_patient", {"name": "Maria Souza"})

    assert result["ok"] is True
    assert result["data"]["created"] is True
    assert scope.patient_id == new_patient.id


@pytest.mark.asyncio
async def test_register_patient_updates_existing():
    scope = _make_scope()
    session = AsyncMock()
    existing = MagicMock(id=uuid.uuid4(), name="", birth_date=None, email=None)

    with patch(
        "app.services.ai.tools.patient_tools.patient_repo.get_by_phone",
        new=AsyncMock(return_value=existing),
    ):
        session.flush = AsyncMock()
        tool = RegisterPatientTool()
        registry = _make_registry([tool], scope, session)
        result = await registry.execute("register_patient", {"name": "Maria Souza"})

    assert result["ok"] is True
    assert result["data"]["created"] is False
    assert scope.patient_id == existing.id


# ── ToolRegistry — erros genéricos ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_registry_tool_not_found():
    scope = _make_scope()
    session = AsyncMock()
    registry = _make_registry([], scope, session)
    result = await registry.execute("nao_existe", {})

    assert result["ok"] is False
    assert result["error"]["code"] == "TOOL_NOT_FOUND"


@pytest.mark.asyncio
async def test_registry_invalid_args_returns_ok_false():
    scope = _make_scope()
    session = AsyncMock()
    tool = CheckInsuranceTool()
    registry = _make_registry([tool], scope, session)
    # check_insurance requer campo "name"
    result = await registry.execute("check_insurance", {})

    assert result["ok"] is False
    assert result["error"]["code"] == "INVALID_ARGS"


# ── to_openai_function JSON schema ────────────────────────────────────────────

def test_to_openai_function_shape():
    tool = CheckInsuranceTool()
    schema = tool.to_openai_function()
    assert schema["type"] == "function"
    assert schema["function"]["name"] == "check_insurance"
    assert "parameters" in schema["function"]
    assert "properties" in schema["function"]["parameters"]
    assert "name" in schema["function"]["parameters"]["properties"]


def test_all_tools_have_valid_openai_function():
    from app.services.ai.tools import ALL_TOOLS

    for tool in ALL_TOOLS:
        schema = tool.to_openai_function()
        assert schema["type"] == "function"
        assert isinstance(schema["function"]["name"], str)
        assert isinstance(schema["function"]["description"], str)
        assert "parameters" in schema["function"]


# ── cancel com paciente errado → erro ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancel_appointment_wrong_patient():
    from app.services.ai.tools.appointment_tools import CancelMyAppointmentTool

    scope = _make_scope(patient_id=uuid.uuid4())
    session = AsyncMock()
    other_patient_id = uuid.uuid4()
    appt = MagicMock(patient_id=other_patient_id)

    with patch(
        "app.services.ai.tools.appointment_tools.appointment_repo.get",
        new=AsyncMock(return_value=appt),
    ):
        tool = CancelMyAppointmentTool()
        registry = _make_registry([tool], scope, session)
        result = await registry.execute(
            "cancel_my_appointment",
            {"appointment_id": str(uuid.uuid4())},
        )

    assert result["ok"] is False
    assert "FORBIDDEN" in result["error"]["message"]


@pytest.mark.asyncio
async def test_create_appointment_without_patient_raises():
    from app.services.ai.tools.appointment_tools import CreateAppointmentRequestTool

    scope = _make_scope(patient_id=None)
    session = AsyncMock()
    tool = CreateAppointmentRequestTool()
    registry = _make_registry([tool], scope, session)
    result = await registry.execute(
        "create_appointment_request",
        {
            "professional_id": str(uuid.uuid4()),
            "specialty_id": str(uuid.uuid4()),
            "starts_at": datetime.now(UTC).isoformat(),
        },
    )

    assert result["ok"] is False
    assert "PATIENT_NOT_REGISTERED" in result["error"]["message"]
