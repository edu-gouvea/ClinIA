"""Testes de integração das ferramentas do agente (banco real)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio

from app.models.conversation import Conversation, ConversationChannel, ConversationStatus
from app.models.insurance import Insurance
from app.models.knowledge import KnowledgeDocument
from app.models.patient import Patient
from app.models.specialty import Specialty
from app.services.ai.tools import ALL_TOOLS
from app.services.ai.tools.base import ToolRegistry, ToolScope

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.clinic import Clinic

pytestmark = pytest.mark.integration


def _scope(clinic: Clinic, **overrides) -> ToolScope:
    return ToolScope(
        clinic_id=overrides.get("clinic_id", clinic.id),
        clinic_timezone=clinic.timezone,
        conversation_id=overrides.get("conversation_id", uuid.uuid4()),
        contact_phone=overrides.get("contact_phone", f"+5511{uuid.uuid4().int % 900000000 + 100000000}"),
        min_booking_notice_hours=overrides.get("min_booking_notice_hours", 2),
        booking_window_days=overrides.get("booking_window_days", 30),
        min_cancel_notice_hours=overrides.get("min_cancel_notice_hours", 24),
        patient_id=overrides.get("patient_id"),
    )


def _registry(scope: ToolScope, session: AsyncSession) -> ToolRegistry:
    return ToolRegistry(tools=ALL_TOOLS, scope=scope, session=session)


# ── fixtures de dados ─────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def specialty(db_session: AsyncSession, clinic_a: Clinic) -> Specialty:
    spec = Specialty(clinic_id=clinic_a.id, name=f"Cardiologia-{uuid.uuid4().hex[:4]}", is_active=True)
    db_session.add(spec)
    await db_session.flush()
    return spec


@pytest_asyncio.fixture
async def insurance(db_session: AsyncSession, clinic_a: Clinic) -> Insurance:
    ins = Insurance(clinic_id=clinic_a.id, name="Unimed Nacional", is_active=True)
    db_session.add(ins)
    await db_session.flush()
    return ins


@pytest_asyncio.fixture
async def knowledge_doc(db_session: AsyncSession, clinic_a: Clinic) -> KnowledgeDocument:
    doc = KnowledgeDocument(
        clinic_id=clinic_a.id,
        title="Preparo para colonoscopia",
        category="procedimentos",
        content="Jejum de 12 horas. Laxante na véspera.",
        is_active=True,
    )
    db_session.add(doc)
    await db_session.flush()
    return doc


@pytest_asyncio.fixture
async def conversation(db_session: AsyncSession, clinic_a: Clinic) -> Conversation:
    conv = Conversation(
        clinic_id=clinic_a.id,
        channel=ConversationChannel.WHATSAPP,
        contact_phone="+5511999990001",
        status=ConversationStatus.OPEN,
    )
    db_session.add(conv)
    await db_session.flush()
    return conv


@pytest_asyncio.fixture
async def registered_patient(db_session: AsyncSession, clinic_a: Clinic, conversation: Conversation) -> Patient:
    patient = Patient(
        clinic_id=clinic_a.id,
        name="João da Silva",
        phone="+5511999990001",
    )
    db_session.add(patient)
    await db_session.flush()
    conversation.patient_id = patient.id
    await db_session.flush()
    return patient


# ── get_clinic_info ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_clinic_info(db_session: AsyncSession, clinic_a: Clinic):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("get_clinic_info", {})
    assert result["ok"] is True
    assert result["data"]["name"] == "Clínica Alpha"
    assert result["data"]["timezone"] == "America/Sao_Paulo"


# ── list_specialties ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_specialties(db_session: AsyncSession, clinic_a: Clinic, specialty: Specialty):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("list_specialties", {})
    assert result["ok"] is True
    ids = [s["id"] for s in result["data"]["specialties"]]
    assert str(specialty.id) in ids


# ── list_insurances / check_insurance ────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_insurances(db_session: AsyncSession, clinic_a: Clinic, insurance: Insurance):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("list_insurances", {})
    assert result["ok"] is True
    names = [i["name"] for i in result["data"]["insurances"]]
    assert "Unimed Nacional" in names


@pytest.mark.asyncio
async def test_check_insurance_accepts_accent_variant(db_session: AsyncSession, clinic_a: Clinic, insurance: Insurance):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("check_insurance", {"name": "unimed nacional"})
    assert result["ok"] is True
    assert result["data"]["accepted"] is True


@pytest.mark.asyncio
async def test_check_insurance_not_accepted(db_session: AsyncSession, clinic_a: Clinic):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("check_insurance", {"name": "Sulamerica"})
    assert result["ok"] is True
    assert result["data"]["accepted"] is False


# ── search_knowledge ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_search_knowledge(db_session: AsyncSession, clinic_a: Clinic, knowledge_doc: KnowledgeDocument):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("search_knowledge", {"query": "colonoscopia"})
    assert result["ok"] is True


# ── register_patient ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_register_patient_creates(db_session: AsyncSession, clinic_a: Clinic, conversation: Conversation):
    phone = f"+5511{uuid.uuid4().int % 900000000 + 100000000}"
    scope = _scope(clinic_a, conversation_id=conversation.id, contact_phone=phone)
    reg = _registry(scope, db_session)
    result = await reg.execute("register_patient", {"name": "Ana Lima"})
    assert result["ok"] is True
    assert result["data"]["created"] is True
    assert scope.patient_id is not None


@pytest.mark.asyncio
async def test_register_patient_idempotent(
    db_session: AsyncSession, clinic_a: Clinic, conversation: Conversation, registered_patient: Patient
):
    scope = _scope(
        clinic_a,
        conversation_id=conversation.id,
        contact_phone=registered_patient.phone,
    )
    reg = _registry(scope, db_session)
    result = await reg.execute("register_patient", {"name": "João da Silva"})
    assert result["ok"] is True
    assert result["data"]["created"] is False
    assert scope.patient_id == registered_patient.id


# ── list_my_appointments ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_my_appointments_without_patient(db_session: AsyncSession, clinic_a: Clinic):
    scope = _scope(clinic_a, patient_id=None)
    reg = _registry(scope, db_session)
    result = await reg.execute("list_my_appointments", {})
    assert result["ok"] is True
    assert result["data"]["appointments"] == []


@pytest.mark.asyncio
async def test_list_my_appointments_with_patient(
    db_session: AsyncSession, clinic_a: Clinic, registered_patient: Patient
):
    scope = _scope(clinic_a, patient_id=registered_patient.id)
    reg = _registry(scope, db_session)
    result = await reg.execute("list_my_appointments", {})
    assert result["ok"] is True
    assert isinstance(result["data"]["appointments"], list)


# ── transfer_to_human ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_transfer_to_human(db_session: AsyncSession, clinic_a: Clinic, conversation: Conversation):
    scope = _scope(clinic_a, conversation_id=conversation.id)
    reg = _registry(scope, db_session)
    result = await reg.execute("transfer_to_human", {"reason": "Paciente solicitou atendente."})
    assert result["ok"] is True
    assert result["data"]["transferred"] is True

    await db_session.refresh(conversation)
    assert conversation.status == ConversationStatus.WAITING_HUMAN


# ── invalid args → ok=false ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_invalid_args_check_insurance(db_session: AsyncSession, clinic_a: Clinic):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    result = await reg.execute("check_insurance", {})  # campo "name" obrigatório
    assert result["ok"] is False
    assert result["error"]["code"] == "INVALID_ARGS"


@pytest.mark.asyncio
async def test_get_available_slots_requires_specialty_or_professional(
    db_session: AsyncSession, clinic_a: Clinic
):
    scope = _scope(clinic_a)
    reg = _registry(scope, db_session)
    from datetime import date
    today = date.today()
    result = await reg.execute(
        "get_available_slots",
        {"date_from": today.isoformat(), "date_to": today.isoformat()},
    )
    assert result["ok"] is False
