"""Testes de integração: endpoints de profissionais."""

from uuid import uuid4

import pytest

from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_list_professionals(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/professionals", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data


async def test_list_professionals_as_attendant(client, attendant_user, test_settings):
    resp = await client.get(
        "/api/v1/professionals", headers=auth_headers(attendant_user, test_settings)
    )
    assert resp.status_code == 200


async def test_list_professionals_professional_forbidden(client, professional_user, test_settings):
    resp = await client.get(
        "/api/v1/professionals", headers=auth_headers(professional_user, test_settings)
    )
    assert resp.status_code == 403


async def test_create_professional(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={
            "name": f"Dr. Teste-{uuid4().hex[:6]}",
            "appointmentDurationMinutes": 30,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["isActive"] is True
    assert data["specialties"] == []
    assert "id" in data


async def test_create_professional_with_specialties(client, admin_user, test_settings):
    sp = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Cardio-{uuid4().hex[:6]}"},
    )
    sp_id = sp.json()["id"]
    resp = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={
            "name": f"Dr. Cardio-{uuid4().hex[:6]}",
            "appointmentDurationMinutes": 60,
            "specialtyIds": [sp_id],
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert len(data["specialties"]) == 1
    assert data["specialties"][0]["id"] == sp_id


async def test_create_professional_attendant_forbidden(client, attendant_user, test_settings):
    resp = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(attendant_user, test_settings),
        json={"name": "Teste", "appointmentDurationMinutes": 30},
    )
    assert resp.status_code == 403


async def test_create_professional_duration_validation(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Teste", "appointmentDurationMinutes": 5},
    )
    assert resp.status_code == 422


async def test_get_professional(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Dr. Get-{uuid4().hex[:6]}", "appointmentDurationMinutes": 30},
    )
    pid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/professionals/{pid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == pid


async def test_get_professional_different_clinic_404(
    client, admin_user, admin_b, test_settings
):
    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_b, test_settings),
        json={"name": f"Dr. B-{uuid4().hex[:6]}", "appointmentDurationMinutes": 30},
    )
    pid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/professionals/{pid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 404


async def test_patch_professional(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Dr. Patch-{uuid4().hex[:6]}", "appointmentDurationMinutes": 30},
    )
    pid = create.json()["id"]
    resp = await client.patch(
        f"/api/v1/professionals/{pid}",
        headers=auth_headers(admin_user, test_settings),
        json={"bio": "Bio atualizada"},
    )
    assert resp.status_code == 200
    assert resp.json()["bio"] == "Bio atualizada"


async def test_put_professional_specialties(client, admin_user, test_settings):
    sp1 = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Sp1-{uuid4().hex[:6]}"},
    )
    sp2 = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Sp2-{uuid4().hex[:6]}"},
    )
    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={
            "name": f"Dr. Specs-{uuid4().hex[:6]}",
            "appointmentDurationMinutes": 30,
            "specialtyIds": [sp1.json()["id"]],
        },
    )
    pid = create.json()["id"]
    resp = await client.put(
        f"/api/v1/professionals/{pid}/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"specialtyIds": [sp2.json()["id"]]},
    )
    assert resp.status_code == 200
    ids = [s["id"] for s in resp.json()["specialties"]]
    assert sp2.json()["id"] in ids
    assert sp1.json()["id"] not in ids


async def test_delete_professional_deactivates(
    client, db_session, admin_user, test_settings
):
    from uuid import UUID

    from sqlalchemy import select

    from app.models.professional import Professional

    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Dr. Del-{uuid4().hex[:6]}", "appointmentDurationMinutes": 30},
    )
    pid = create.json()["id"]
    resp = await client.delete(
        f"/api/v1/professionals/{pid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 204
    row = (
        await db_session.execute(
            select(Professional).where(Professional.id == UUID(pid))
        )
    ).scalar_one()
    assert row.is_active is False


async def test_delete_professional_not_found(client, admin_user, test_settings):
    resp = await client.delete(
        f"/api/v1/professionals/{uuid4()}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


async def test_delete_professional_with_future_appointments_409(
    client, db_session, admin_user, test_settings
):
    """DELETE deve retornar 409 se profissional tem agendamentos futuros pending/confirmed."""
    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    from app.models.appointment import (
        Appointment,
        AppointmentSource,
        AppointmentStatus,
        PaymentType,
    )
    from app.models.patient import Patient
    from app.models.specialty import Specialty

    create = await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Dr. FutureAppt-{uuid4().hex[:6]}", "appointmentDurationMinutes": 30},
    )
    assert create.status_code == 201
    pid = UUID(create.json()["id"])

    # Cria patient e specialty diretamente no db_session
    patient = Patient(
        clinic_id=admin_user.clinic_id,
        name="Paciente Teste Futuro",
        phone=f"+55819{uuid4().int % 100000000:08d}",
    )
    specialty = Specialty(
        clinic_id=admin_user.clinic_id,
        name=f"Esp-{uuid4().hex[:6]}",
    )
    db_session.add_all([patient, specialty])
    await db_session.flush()

    future = datetime.now(UTC) + timedelta(days=2)
    appt = Appointment(
        clinic_id=admin_user.clinic_id,
        patient_id=patient.id,
        professional_id=pid,
        specialty_id=specialty.id,
        specialty_name=specialty.name,
        starts_at=future,
        ends_at=future + timedelta(minutes=30),
        status=AppointmentStatus.CONFIRMED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    db_session.add(appt)
    await db_session.flush()

    resp = await client.delete(
        f"/api/v1/professionals/{pid}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 409
    data = resp.json()
    assert data["error"]["code"] == "CONFLICT"
    assert len(data["error"]["details"]["appointments"]) >= 1


async def test_list_professionals_name_filter(client, admin_user, test_settings):
    unique = uuid4().hex[:8]
    await client.post(
        "/api/v1/professionals",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"BuscaNome-{unique}", "appointmentDurationMinutes": 30},
    )
    resp = await client.get(
        f"/api/v1/professionals?q=BuscaNome-{unique}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    assert any(unique in p["name"] for p in data["items"])
