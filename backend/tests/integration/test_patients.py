"""Testes de integração: endpoints de pacientes."""

from uuid import uuid4

import pytest

from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_create_patient(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Ana-{uuid4().hex[:6]}", "phone": "81900001234"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["phone"] == "+5581900001234"
    assert "id" in data


async def test_create_patient_duplicate_phone_409(client, admin_user, test_settings):
    phone = f"819{uuid4().int % 10000000:07d}"
    await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Paciente A", "phone": phone},
    )
    resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Paciente B", "phone": phone},
    )
    assert resp.status_code == 409
    assert "existingId" in resp.json()["error"]["details"]


async def test_create_patient_invalid_phone(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Teste", "phone": "naoeum telefone"},
    )
    assert resp.status_code == 422


async def test_create_patient_future_birth_date(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Teste", "phone": "81900009999", "birthDate": "2099-01-01"},
    )
    assert resp.status_code == 422


async def test_get_patient(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Get-{uuid4().hex[:6]}", "phone": f"819{uuid4().int % 10000000:07d}"},
    )
    pid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/patients/{pid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == pid


async def test_patch_patient(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Patch-{uuid4().hex[:6]}", "phone": f"819{uuid4().int % 10000000:07d}"},
    )
    pid = create.json()["id"]
    resp = await client.patch(
        f"/api/v1/patients/{pid}",
        headers=auth_headers(admin_user, test_settings),
        json={"notes": "Preferência: manhã"},
    )
    assert resp.status_code == 200
    assert resp.json()["notes"] == "Preferência: manhã"


async def test_get_patient_cross_clinic_404(client, admin_user, admin_b, test_settings):
    create = await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_b, test_settings),
        json={"name": f"ClínicaB-{uuid4().hex[:6]}", "phone": f"819{uuid4().int % 10000000:07d}"},
    )
    pid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/patients/{pid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 404


async def test_list_patients_search_by_name(client, admin_user, test_settings):
    unique = uuid4().hex[:8]
    await client.post(
        "/api/v1/patients",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"BuscaNome-{unique}", "phone": f"819{uuid4().int % 10000000:07d}"},
    )
    resp = await client.get(
        f"/api/v1/patients?q=BuscaNome-{unique}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    assert any(unique in p["name"] for p in data["items"])


async def test_create_patient_attendant_ok(client, attendant_user, test_settings):
    resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers(attendant_user, test_settings),
        json={"name": f"Attendant-{uuid4().hex[:6]}", "phone": f"819{uuid4().int % 10000000:07d}"},
    )
    assert resp.status_code == 201
