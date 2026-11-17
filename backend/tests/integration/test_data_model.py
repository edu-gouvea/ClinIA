"""Testes de integração para restrições do modelo de dados."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.appointment import Appointment, AppointmentSource, AppointmentStatus, PaymentType
from app.models.clinic import Clinic
from app.models.conversation import Conversation, ConversationChannel, ConversationStatus
from app.models.knowledge import KnowledgeCategory, KnowledgeDocument
from app.models.patient import Patient
from app.models.professional import Professional
from app.models.specialty import Specialty

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Fixtures de suporte
# ---------------------------------------------------------------------------


@pytest.fixture
async def clinic(db_session):
    obj = Clinic(name="Clínica Teste", slug=f"clinica-{uuid.uuid4().hex[:8]}")
    db_session.add(obj)
    await db_session.flush()
    return obj


@pytest.fixture
async def specialty(db_session, clinic):
    obj = Specialty(clinic_id=clinic.id, name="Clínica Geral")
    db_session.add(obj)
    await db_session.flush()
    return obj


@pytest.fixture
async def professional(db_session, clinic):
    obj = Professional(
        clinic_id=clinic.id,
        name="Dr. Teste",
        appointment_duration_minutes=30,
    )
    db_session.add(obj)
    await db_session.flush()
    return obj


@pytest.fixture
async def patient(db_session, clinic):
    obj = Patient(clinic_id=clinic.id, name="Paciente Teste", phone="+5581900001234")
    db_session.add(obj)
    await db_session.flush()
    return obj


def _make_appointment(clinic, patient, professional, specialty, starts_at, duration_min=30, status=AppointmentStatus.CONFIRMED):
    ends_at = starts_at + timedelta(minutes=duration_min)
    return Appointment(
        clinic_id=clinic.id,
        patient_id=patient.id,
        professional_id=professional.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=starts_at,
        ends_at=ends_at,
        status=status,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )


# ---------------------------------------------------------------------------
# Testes: restrição EXCLUDE em appointments
# ---------------------------------------------------------------------------


async def test_exclude_blocks_overlap_confirmed_vs_pending(db_session, clinic, patient, professional, specialty):
    """Dois agendamentos sobrepostos (confirmed + pending) devem falhar."""
    t0 = datetime(2030, 6, 10, 9, 0, tzinfo=UTC)

    appt1 = _make_appointment(clinic, patient, professional, specialty, t0, status=AppointmentStatus.CONFIRMED)
    db_session.add(appt1)
    await db_session.flush()

    appt2 = _make_appointment(clinic, patient, professional, specialty, t0 + timedelta(minutes=15), status=AppointmentStatus.PENDING)
    db_session.add(appt2)
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_exclude_allows_overlap_when_cancelled(db_session, clinic, patient, professional, specialty):
    """Sobreposição é permitida se um dos agendamentos está cancelado."""
    t0 = datetime(2030, 6, 11, 9, 0, tzinfo=UTC)

    appt1 = _make_appointment(clinic, patient, professional, specialty, t0, status=AppointmentStatus.CANCELLED)
    db_session.add(appt1)
    await db_session.flush()

    appt2 = _make_appointment(clinic, patient, professional, specialty, t0, status=AppointmentStatus.CONFIRMED)
    db_session.add(appt2)
    await db_session.flush()  # não deve levantar IntegrityError


async def test_exclude_allows_no_overlap(db_session, clinic, patient, professional, specialty):
    """Dois agendamentos sem sobreposição devem funcionar normalmente."""
    t0 = datetime(2030, 6, 12, 9, 0, tzinfo=UTC)

    appt1 = _make_appointment(clinic, patient, professional, specialty, t0, duration_min=30, status=AppointmentStatus.CONFIRMED)
    db_session.add(appt1)
    await db_session.flush()

    appt2 = _make_appointment(clinic, patient, professional, specialty, t0 + timedelta(minutes=30), duration_min=30, status=AppointmentStatus.CONFIRMED)
    db_session.add(appt2)
    await db_session.flush()  # não deve levantar IntegrityError


# ---------------------------------------------------------------------------
# Testes: índice único parcial em conversations
# ---------------------------------------------------------------------------


async def test_conversation_unique_open_per_phone(db_session, clinic):
    """Só pode haver uma conversa aberta por telefone+canal+clínica."""
    phone = "+5581900009999"

    conv1 = Conversation(
        clinic_id=clinic.id,
        channel=ConversationChannel.WHATSAPP,
        contact_phone=phone,
        status=ConversationStatus.BOT,
    )
    db_session.add(conv1)
    await db_session.flush()

    conv2 = Conversation(
        clinic_id=clinic.id,
        channel=ConversationChannel.WHATSAPP,
        contact_phone=phone,
        status=ConversationStatus.HUMAN,
    )
    db_session.add(conv2)
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_conversation_allows_new_after_closed(db_session, clinic):
    """Após fechar a conversa, um novo contato do mesmo telefone é permitido."""
    phone = "+5581900008888"

    conv1 = Conversation(
        clinic_id=clinic.id,
        channel=ConversationChannel.WHATSAPP,
        contact_phone=phone,
        status=ConversationStatus.CLOSED,
    )
    db_session.add(conv1)
    await db_session.flush()

    conv2 = Conversation(
        clinic_id=clinic.id,
        channel=ConversationChannel.WHATSAPP,
        contact_phone=phone,
        status=ConversationStatus.BOT,
    )
    db_session.add(conv2)
    await db_session.flush()  # deve funcionar (closed não entra no índice parcial)


# ---------------------------------------------------------------------------
# Testes: unicidade de paciente por telefone e clínica
# ---------------------------------------------------------------------------


async def test_patient_phone_unique_per_clinic(db_session, clinic):
    """Mesmo telefone na mesma clínica deve falhar."""
    phone = "+5581900007777"

    db_session.add(Patient(clinic_id=clinic.id, name="Paciente A", phone=phone))
    await db_session.flush()

    db_session.add(Patient(clinic_id=clinic.id, name="Paciente B", phone=phone))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_patient_phone_allowed_across_clinics(db_session):
    """Mesmo telefone em clínicas diferentes é permitido."""
    phone = "+5581900006666"

    clinic_a = Clinic(name="Clínica A", slug=f"clinica-a-{uuid.uuid4().hex[:6]}")
    clinic_b = Clinic(name="Clínica B", slug=f"clinica-b-{uuid.uuid4().hex[:6]}")
    db_session.add_all([clinic_a, clinic_b])
    await db_session.flush()

    db_session.add(Patient(clinic_id=clinic_a.id, name="Paciente A", phone=phone))
    db_session.add(Patient(clinic_id=clinic_b.id, name="Paciente B", phone=phone))
    await db_session.flush()  # deve funcionar


# ---------------------------------------------------------------------------
# Testes: busca full-text em knowledge_documents
# ---------------------------------------------------------------------------


async def test_fts_finds_preparation_document(db_session, clinic):
    """Busca por 'preparacao exame' deve encontrar o documento de preparação."""
    db_session.add(
        KnowledgeDocument(
            clinic_id=clinic.id,
            title="Preparação para exames",
            category=KnowledgeCategory.PREPARATION,
            content="Para exames em jejum é necessário ficar 8 horas sem comer.",
        )
    )
    db_session.add(
        KnowledgeDocument(
            clinic_id=clinic.id,
            title="Horário de funcionamento",
            category=KnowledgeCategory.GENERAL,
            content="Segunda a sexta das 8h às 18h.",
        )
    )
    await db_session.flush()

    result = await db_session.execute(
        text(
            "SELECT title FROM knowledge_documents "
            "WHERE clinic_id = :cid "
            "  AND search_vector @@ websearch_to_tsquery('pt_unaccent', 'preparacao exame') "
            "ORDER BY ts_rank(search_vector, websearch_to_tsquery('pt_unaccent', 'preparacao exame')) DESC"
        ),
        {"cid": clinic.id},
    )
    rows = result.fetchall()
    assert len(rows) >= 1
    assert rows[0][0] == "Preparação para exames"
