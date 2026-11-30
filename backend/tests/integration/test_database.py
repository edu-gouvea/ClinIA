"""Banco: migrações, seed, isolamento por clínica (RLS) e travas do esquema."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.database import enter_clinic, leave_clinic
from app.core.security import verify_password
from app.models import (
    AuditEvent,
    CalendarEntry,
    Clinic,
    Conversation,
    HumanHandoff,
    KnowledgeDocument,
    Message,
    Patient,
    Professional,
    User,
)
from app.seed import CLINIC_SLUG, DEFAULT_PASSWORD, seed_demo, stable_id

pytestmark = pytest.mark.integration

NOW = datetime(2026, 3, 11, 13, 15, tzinfo=UTC)  # quarta-feira, 10:15 em Recife


@pytest.fixture
async def clinic_id(db_session):
    return await seed_demo(db_session, now=NOW)


async def _other_clinic(session) -> uuid.UUID:
    other = uuid.uuid4()
    await leave_clinic(session)
    await session.execute(text("SELECT set_config('clinia.clinic_id', :id, true)"), {"id": str(other)})
    session.add(Clinic(id=other, name="Outra Clínica", slug="outra"))
    session.add(Patient(clinic_id=other, name="Paciente de Outra", phone="81911112222"))
    await session.flush()
    return other


async def test_migrations_create_schema_and_version(db_session):
    tables = await db_session.scalars(
        text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'clinia'")
    )
    names = set(tables)
    assert {"clinics", "calendar_entries", "messages", "audit_events"} <= names
    assert {"channel_messages", "assistant_entries", "ai_runs"} <= names
    assert {"appointments", "calendar_blocks"} <= names  # views
    assert await db_session.scalar(text("SELECT version_num FROM public.alembic_version")) == "0003"


async def test_models_match_database_columns(db_session):
    """Os modelos não geram o DDL, então conferimos que não se afastaram das migrações."""
    from app.core.database import Base

    rows = await db_session.execute(
        text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'clinia'")
    )
    actual: dict[str, set[str]] = {}
    for table, column in rows:
        actual.setdefault(table, set()).add(column)
    for table in Base.metadata.tables.values():
        assert {c.name for c in table.columns} == actual[table.name], table.name


async def test_seed_creates_demo_clinic(db_session, clinic_id):
    await enter_clinic(db_session, clinic_id)
    count = lambda model, *where: db_session.scalar(select(func.count()).select_from(model).where(*where))  # noqa: E731

    assert await count(User) == 3
    assert await count(Patient) == 24
    assert await count(Professional) == 4
    assert await count(KnowledgeDocument) == 4
    assert await count(Conversation) == 8
    assert await count(HumanHandoff) == 6
    assert await count(CalendarEntry, CalendarEntry.kind == "block") == 3
    assert await count(CalendarEntry, CalendarEntry.kind == "appointment") > 1000
    assert await count(Message) > 30

    past_open = await count(
        CalendarEntry, CalendarEntry.status.in_(("realizada", "falta")), CalendarEntry.ends_at > NOW
    )
    assert past_open == 0, "desfecho só existe para consulta que já terminou"
    assert await count(Message, Message.created_at > NOW) == 0

    anchor = await db_session.get(CalendarEntry, stable_id("appt-ana"))
    assert anchor.status == "agendada"
    assert anchor.starts_at == datetime(2026, 3, 11, 14, 30, tzinfo=UTC)  # 11:30 em Recife

    admin = await db_session.scalar(select(User).where(User.role == "admin"))
    assert verify_password(DEFAULT_PASSWORD, admin.password_hash)
    assert not verify_password("errada", admin.password_hash)


async def test_seed_is_idempotent(db_session, clinic_id):
    assert clinic_id == stable_id("clinic")
    assert await seed_demo(db_session, now=NOW) is None
    assert await db_session.scalar(select(func.count()).select_from(Clinic).where(Clinic.slug == CLINIC_SLUG)) == 1


async def test_rls_hides_other_clinics(db_session, clinic_id):
    other = await _other_clinic(db_session)

    await enter_clinic(db_session, clinic_id)
    assert await db_session.scalar(select(func.count()).select_from(Patient)) == 24
    assert await db_session.scalar(select(func.count()).select_from(Clinic)) == 1

    await enter_clinic(db_session, other)
    names = list(await db_session.scalars(select(Patient.name)))
    assert names == ["Paciente de Outra"]


async def test_rls_denies_everything_without_clinic_context(db_session, clinic_id):
    await db_session.execute(text("SET LOCAL ROLE clinia_app"))
    await db_session.execute(text("SELECT set_config('clinia.clinic_id', '', true)"))
    assert await db_session.scalar(select(func.count()).select_from(Patient)) == 0


async def test_rls_blocks_writing_into_another_clinic(db_session, clinic_id):
    other = await _other_clinic(db_session)
    await enter_clinic(db_session, clinic_id)
    db_session.add(Patient(clinic_id=other, name="Invasor", phone="81933334444"))
    with pytest.raises(DBAPIError, match="row-level security"):
        await db_session.flush()


async def test_app_role_cannot_delete_patients_or_touch_audit(db_session, clinic_id):
    await enter_clinic(db_session, clinic_id)
    async with db_session.begin_nested() as savepoint:
        with pytest.raises(DBAPIError, match="permission denied"):
            await db_session.execute(text("DELETE FROM clinia.patients"))
        await savepoint.rollback()
    async with db_session.begin_nested() as savepoint:
        with pytest.raises(DBAPIError, match="permission denied"):
            await db_session.execute(text("UPDATE clinia.audit_events SET event_type = 'x'"))
        await savepoint.rollback()

    # Acrescentar auditoria continua permitido.
    db_session.add(
        AuditEvent(clinic_id=clinic_id, event_type="test.event", entity_type="patient", entity_id=uuid.uuid4())
    )
    await db_session.flush()


async def test_audit_is_immutable_even_for_owner(db_session, clinic_id):
    with pytest.raises(DBAPIError, match="auditoria"):
        await db_session.execute(text("DELETE FROM clinia.audit_events"))


async def test_overlapping_appointments_are_rejected(db_session, clinic_id):
    await enter_clinic(db_session, clinic_id)
    anchor = await db_session.get(CalendarEntry, stable_id("appt-ana"))

    def entry(**overrides) -> CalendarEntry:
        values = {
            "clinic_id": clinic_id,
            "professional_id": anchor.professional_id,
            "patient_id": stable_id("patient-20"),
            "specialty_id": anchor.specialty_id,
            "kind": "appointment",
            "starts_at": anchor.starts_at + timedelta(minutes=15),
            "ends_at": anchor.ends_at + timedelta(minutes=15),
            "status": "agendada",
        }
        return CalendarEntry(**(values | overrides))

    async with db_session.begin_nested() as savepoint:
        db_session.add(entry())
        with pytest.raises(IntegrityError, match="professional_no_overlap"):
            await db_session.flush()
        await savepoint.rollback()

    async with db_session.begin_nested() as savepoint:
        # Outra profissional, mesma paciente no mesmo horário.
        db_session.add(
            entry(
                professional_id=stable_id("pro-bianca"),
                specialty_id=stable_id("specialty-Fisioterapia"),
                patient_id=anchor.patient_id,
            )
        )
        with pytest.raises(IntegrityError, match="patient_no_overlap"):
            await db_session.flush()
        await savepoint.rollback()

    # Consulta cancelada não ocupa o horário.
    db_session.add(entry(status="cancelada"))
    await db_session.flush()


async def test_clinic_context_does_not_leak_to_the_next_transaction(db_engine):
    async with db_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("SET LOCAL ROLE clinia_app"))
            await conn.execute(text("SELECT set_config('clinia.clinic_id', :id, true)"), {"id": str(uuid.uuid4())})
        async with conn.begin():
            assert await conn.scalar(text("SELECT current_user")) != "clinia_app"
            assert not await conn.scalar(text("SELECT current_setting('clinia.clinic_id', true)"))
