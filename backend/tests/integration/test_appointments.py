"""Testes de integração: endpoints de agendamentos."""

import asyncio
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.availability import AvailabilityRule
from app.models.patient import Patient
from app.models.professional import Professional
from app.models.specialty import Specialty
from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


def _next_weekday(weekday: int, hour: int = 9) -> datetime:
    """Retorna o próximo datetime com o weekday dado (0=Mon…6=Sun) às hour:00 UTC."""
    now = datetime.now(UTC)
    days_ahead = (weekday - now.weekday()) % 7 or 7
    target = now + timedelta(days=days_ahead)
    return target.replace(hour=hour, minute=0, second=0, microsecond=0, tzinfo=UTC)


def _next_monday_9am() -> datetime:
    return _next_weekday(0, 9)


@pytest_asyncio.fixture
async def specialty(db_session: AsyncSession, clinic_a):
    sp = Specialty(clinic_id=clinic_a.id, name=f"Esp-{uuid4().hex[:6]}", is_active=True)
    db_session.add(sp)
    await db_session.flush()
    return sp


@pytest_asyncio.fixture
async def prof_with_rules(db_session: AsyncSession, clinic_a, specialty):
    prof = Professional(
        clinic_id=clinic_a.id,
        name=f"Dr-{uuid4().hex[:6]}",
        appointment_duration_minutes=30,
        is_active=True,
    )
    db_session.add(prof)
    await db_session.flush()

    for wd in range(5):
        rule = AvailabilityRule(
            clinic_id=clinic_a.id,
            professional_id=prof.id,
            weekday=wd,
            start_time=time(8, 0),
            end_time=time(18, 0),
        )
        db_session.add(rule)
    await db_session.flush()

    from sqlalchemy import insert

    from app.models.professional import professional_specialties
    await db_session.execute(
        insert(professional_specialties).values(
            professional_id=prof.id, specialty_id=specialty.id
        )
    )
    await db_session.flush()
    return prof


@pytest_asyncio.fixture
async def patient(db_session: AsyncSession, clinic_a):
    p = Patient(
        clinic_id=clinic_a.id,
        name=f"Paciente-{uuid4().hex[:6]}",
        phone=f"+5581{uuid4().int % 100000000:08d}",
    )
    db_session.add(p)
    await db_session.flush()
    return p


def _appt_body(patient, prof_with_rules, specialty, starts_at: datetime | None = None) -> dict:
    if starts_at is None:
        starts_at = _next_monday_9am()
    return {
        "patientId": str(patient.id),
        "professionalId": str(prof_with_rules.id),
        "specialtyId": str(specialty.id),
        "startsAt": starts_at.isoformat(),
        "paymentType": "private",
    }


async def _create_appt(client, admin_user, test_settings, body: dict) -> dict:
    resp = await client.post(
        "/api/v1/appointments",
        headers=auth_headers(admin_user, test_settings),
        json=body,
    )
    return resp


async def test_create_appointment(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty)
    resp = await _create_appt(client, admin_user, test_settings, body)
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["patientId"] == str(patient.id)
    assert data["professionalId"] == str(prof_with_rules.id)


async def test_create_appointment_slot_unavailable(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    # Horário em dia sem regra (weekend: Saturday = weekday 5)
    next_saturday = _next_weekday(5, 9)
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=next_saturday)
    resp = await _create_appt(client, admin_user, test_settings, body)
    assert resp.status_code in (409, 422)


async def test_create_appointment_attendant_ok(
    client, attendant_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(0, 10))
    resp = await client.post(
        "/api/v1/appointments",
        headers=auth_headers(attendant_user, test_settings),
        json=body,
    )
    assert resp.status_code == 201


async def test_create_appointment_professional_forbidden(
    client, professional_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty)
    resp = await client.post(
        "/api/v1/appointments",
        headers=auth_headers(professional_user, test_settings),
        json=body,
    )
    assert resp.status_code == 403


async def test_confirm_appointment(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(1, 9))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    appt_id = create.json()["id"]

    resp = await client.post(
        f"/api/v1/appointments/{appt_id}/confirm",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204

    get_resp = await client.get(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert get_resp.json()["status"] == "confirmed"


async def test_reject_appointment(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(1, 10))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    appt_id = create.json()["id"]

    resp = await client.post(
        f"/api/v1/appointments/{appt_id}/reject",
        headers=auth_headers(admin_user, test_settings),
        json={"reason": "Horário indisponível"},
    )
    assert resp.status_code == 204

    get_resp = await client.get(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert get_resp.json()["status"] == "rejected"


async def test_cancel_appointment(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(1, 11))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    appt_id = create.json()["id"]

    resp = await client.post(
        f"/api/v1/appointments/{appt_id}/cancel",
        headers=auth_headers(admin_user, test_settings),
        json={"reason": "Solicitação do paciente"},
    )
    assert resp.status_code == 204


async def test_complete_appointment(
    client, db_session, admin_user, test_settings, patient, prof_with_rules, specialty
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    past_start = datetime.now(UTC) - timedelta(hours=2)
    past_end = past_start + timedelta(minutes=30)
    appt = Appointment(
        clinic_id=admin_user.clinic_id,
        patient_id=patient.id,
        professional_id=prof_with_rules.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=past_start,
        ends_at=past_end,
        status=AppointmentStatus.CONFIRMED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt)
    await db_session.flush()

    resp = await client.post(
        f"/api/v1/appointments/{appt.id}/complete",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204


async def test_no_show_appointment(
    client, db_session, admin_user, test_settings, patient, prof_with_rules, specialty
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    past_start = datetime.now(UTC) - timedelta(hours=1)
    past_end = past_start + timedelta(minutes=30)
    appt = Appointment(
        clinic_id=admin_user.clinic_id,
        patient_id=patient.id,
        professional_id=prof_with_rules.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=past_start,
        ends_at=past_end,
        status=AppointmentStatus.CONFIRMED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt)
    await db_session.flush()

    resp = await client.post(
        f"/api/v1/appointments/{appt.id}/no-show",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204


async def test_complete_before_starts_422(
    client, db_session, admin_user, test_settings, patient, prof_with_rules, specialty
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    future_start = datetime.now(UTC) + timedelta(hours=2)
    future_end = future_start + timedelta(minutes=30)
    appt = Appointment(
        clinic_id=admin_user.clinic_id,
        patient_id=patient.id,
        professional_id=prof_with_rules.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=future_start,
        ends_at=future_end,
        status=AppointmentStatus.CONFIRMED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt)
    await db_session.flush()

    resp = await client.post(
        f"/api/v1/appointments/{appt.id}/complete",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 422


async def test_invalid_transition_409(
    client, db_session, admin_user, test_settings, patient, prof_with_rules, specialty
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    future_start = datetime.now(UTC) + timedelta(days=2)
    future_end = future_start + timedelta(minutes=30)
    appt = Appointment(
        clinic_id=admin_user.clinic_id,
        patient_id=patient.id,
        professional_id=prof_with_rules.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=future_start,
        ends_at=future_end,
        status=AppointmentStatus.REJECTED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt)
    await db_session.flush()

    resp = await client.post(
        f"/api/v1/appointments/{appt.id}/confirm",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["details"]["code"] == "INVALID_STATUS_TRANSITION"


async def test_reschedule_creates_pending(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(2, 9))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    appt_id = create.json()["id"]

    new_body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(2, 10))
    resp = await client.post(
        f"/api/v1/appointments/{appt_id}/reschedule",
        headers=auth_headers(admin_user, test_settings),
        json=new_body,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["rescheduledFromId"] == appt_id


async def test_reschedule_already_pending_409(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(3, 9))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    appt_id = create.json()["id"]

    new_body1 = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(3, 10))
    r1 = await client.post(
        f"/api/v1/appointments/{appt_id}/reschedule",
        headers=auth_headers(admin_user, test_settings),
        json=new_body1,
    )
    assert r1.status_code == 201

    new_body2 = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(3, 11))
    r2 = await client.post(
        f"/api/v1/appointments/{appt_id}/reschedule",
        headers=auth_headers(admin_user, test_settings),
        json=new_body2,
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["details"]["code"] == "RESCHEDULE_ALREADY_PENDING"


async def test_reschedule_confirm_cancels_original(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(4, 9))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    orig_id = create.json()["id"]

    new_body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(4, 10))
    rsch = await client.post(
        f"/api/v1/appointments/{orig_id}/reschedule",
        headers=auth_headers(admin_user, test_settings),
        json=new_body,
    )
    assert rsch.status_code == 201
    new_id = rsch.json()["id"]

    confirm = await client.post(
        f"/api/v1/appointments/{new_id}/confirm",
        headers=auth_headers(admin_user, test_settings),
    )
    assert confirm.status_code == 204

    orig_resp = await client.get(
        f"/api/v1/appointments/{orig_id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert orig_resp.json()["status"] == "cancelled"
    assert orig_resp.json()["cancellationReason"] == "remarcado"


async def test_reschedule_reject_keeps_original(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(0, 14))
    create = await _create_appt(client, admin_user, test_settings, body)
    assert create.status_code == 201
    orig_id = create.json()["id"]

    new_body = _appt_body(patient, prof_with_rules, specialty, starts_at=_next_weekday(0, 15))
    rsch = await client.post(
        f"/api/v1/appointments/{orig_id}/reschedule",
        headers=auth_headers(admin_user, test_settings),
        json=new_body,
    )
    assert rsch.status_code == 201
    new_id = rsch.json()["id"]

    reject = await client.post(
        f"/api/v1/appointments/{new_id}/reject",
        headers=auth_headers(admin_user, test_settings),
    )
    assert reject.status_code == 204

    orig_resp = await client.get(
        f"/api/v1/appointments/{orig_id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert orig_resp.json()["status"] == "pending"


async def test_professional_sees_only_own_appointments(
    client, db_session, admin_user, professional_user, test_settings,
    patient, prof_with_rules, specialty, clinic_a
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    # Link professional_user to prof_with_rules
    prof_with_rules.user_id = professional_user.id
    await db_session.flush()

    # Another professional with an appointment
    other_prof = Professional(
        clinic_id=clinic_a.id,
        name=f"OutroDr-{uuid4().hex[:6]}",
        appointment_duration_minutes=30,
        is_active=True,
    )
    db_session.add(other_prof)
    await db_session.flush()

    future = datetime.now(UTC) + timedelta(days=5)
    own_appt = Appointment(
        clinic_id=clinic_a.id,
        patient_id=patient.id,
        professional_id=prof_with_rules.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=future,
        ends_at=future + timedelta(minutes=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    other_appt = Appointment(
        clinic_id=clinic_a.id,
        patient_id=patient.id,
        professional_id=other_prof.id,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=future + timedelta(hours=1),
        ends_at=future + timedelta(hours=1, minutes=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add_all([own_appt, other_appt])
    await db_session.flush()

    resp = await client.get(
        "/api/v1/appointments",
        headers=auth_headers(professional_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    ids = [a["id"] for a in data["items"]]
    assert str(own_appt.id) in ids
    assert str(other_appt.id) not in ids


async def test_cross_clinic_404(
    client, db_session, admin_user, admin_b, test_settings, clinic_b
):
    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )

    # Create a patient and professional in clinic_b
    patient_b = Patient(
        clinic_id=clinic_b.id,
        name="Paciente B",
        phone=f"+5581{uuid4().int % 100000000:08d}",
    )
    prof_b = Professional(
        clinic_id=clinic_b.id,
        name="Dr. B",
        appointment_duration_minutes=30,
        is_active=True,
    )
    sp_b = Specialty(clinic_id=clinic_b.id, name=f"EspB-{uuid4().hex[:6]}", is_active=True)
    db_session.add_all([patient_b, prof_b, sp_b])
    await db_session.flush()

    future = datetime.now(UTC) + timedelta(days=5)
    appt_b = Appointment(
        clinic_id=clinic_b.id,
        patient_id=patient_b.id,
        professional_id=prof_b.id,
        specialty_id=sp_b.id,
        specialty_name=sp_b.name,
        starts_at=future,
        ends_at=future + timedelta(minutes=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt_b)
    await db_session.flush()

    resp = await client.get(
        f"/api/v1/appointments/{appt_b.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


@pytest.mark.xfail(strict=False, reason="EXCLUDE constraint requer btree_gist no banco de teste")
async def test_concurrent_same_slot(
    client, admin_user, test_settings, patient, prof_with_rules, specialty
):
    starts_at = _next_weekday(0, 16)
    body = _appt_body(patient, prof_with_rules, specialty, starts_at=starts_at)
    headers = auth_headers(admin_user, test_settings)

    results = await asyncio.gather(
        client.post("/api/v1/appointments", headers=headers, json=body),
        client.post("/api/v1/appointments", headers=headers, json=body),
        return_exceptions=True,
    )
    statuses = sorted(
        r.status_code for r in results if hasattr(r, "status_code")
    )
    assert statuses == [201, 409]
