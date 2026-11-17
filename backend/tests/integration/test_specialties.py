"""Testes de integração: endpoints de especialidades."""

from uuid import uuid4

import pytest

from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_list_specialties_as_admin(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/specialties", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data


async def test_list_specialties_as_professional(client, professional_user, test_settings):
    resp = await client.get(
        "/api/v1/specialties", headers=auth_headers(professional_user, test_settings)
    )
    assert resp.status_code == 200


async def test_list_specialties_unauthenticated(client):
    resp = await client.get("/api/v1/specialties")
    assert resp.status_code == 401


async def test_create_specialty(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Cardiologia-{uuid4().hex[:6]}", "description": "Coração"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["isActive"] is True
    assert "id" in data


async def test_create_specialty_duplicate_name_409(client, admin_user, test_settings):
    name = f"Fisio-{uuid4().hex[:6]}"
    r1 = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": name},
    )
    assert r1.status_code == 201
    r2 = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": name},
    )
    assert r2.status_code == 409
    assert "existingId" in r2.json()["error"]["details"]


async def test_create_specialty_attendant_forbidden(client, attendant_user, test_settings):
    resp = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(attendant_user, test_settings),
        json={"name": "Teste"},
    )
    assert resp.status_code == 403


async def test_get_specialty(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Ortopedia-{uuid4().hex[:6]}"},
    )
    sid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/specialties/{sid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == sid


async def test_get_specialty_different_clinic_404(
    client, admin_user, admin_b, test_settings
):
    create = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_b, test_settings),
        json={"name": f"Dermato-{uuid4().hex[:6]}"},
    )
    sid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/specialties/{sid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 404


async def test_patch_specialty(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Neuro-{uuid4().hex[:6]}"},
    )
    sid = create.json()["id"]
    resp = await client.patch(
        f"/api/v1/specialties/{sid}",
        headers=auth_headers(admin_user, test_settings),
        json={"description": "Atualizado"},
    )
    assert resp.status_code == 200
    assert resp.json()["description"] == "Atualizado"


async def test_delete_specialty_deactivates(client, db_session, admin_user, test_settings):
    from uuid import UUID

    from sqlalchemy import select

    from app.models.specialty import Specialty

    create = await client.post(
        "/api/v1/specialties",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Oftalmo-{uuid4().hex[:6]}"},
    )
    sid = create.json()["id"]
    resp = await client.delete(
        f"/api/v1/specialties/{sid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 204
    row = (
        await db_session.execute(select(Specialty).where(Specialty.id == UUID(sid)))
    ).scalar_one()
    assert row.is_active is False


async def test_delete_specialty_not_found(client, admin_user, test_settings):
    resp = await client.delete(
        f"/api/v1/specialties/{uuid4()}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404
