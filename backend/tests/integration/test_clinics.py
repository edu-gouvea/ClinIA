"""Testes de integração: endpoints de clínicas."""

import pytest

from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_list_clinics_no_auth(client):
    resp = await client.get("/api/v1/clinics")
    assert resp.status_code == 401


async def test_list_clinics_as_admin_forbidden(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/clinics", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 403


async def test_list_clinics_as_superadmin(client, superadmin_user, test_settings):
    resp = await client.get(
        "/api/v1/clinics", headers=auth_headers(superadmin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data


async def test_create_clinic_as_superadmin(client, superadmin_user, test_settings):
    resp = await client.post(
        "/api/v1/clinics",
        headers=auth_headers(superadmin_user, test_settings),
        json={
            "name": "Nova Clínica",
            "slug": "nova-clinica-test-unique",
            "adminName": "Admin Nova",
            "adminEmail": "adminnova@nova.com",
            "adminPassword": "securepass123",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["slug"] == "nova-clinica-test-unique"


async def test_create_clinic_duplicate_slug(client, superadmin_user, test_settings, clinic_a):
    resp = await client.post(
        "/api/v1/clinics",
        headers=auth_headers(superadmin_user, test_settings),
        json={
            "name": "Duplicada",
            "slug": clinic_a.slug,
            "adminName": "Admin",
            "adminEmail": "dup@dup.com",
            "adminPassword": "securepass123",
        },
    )
    assert resp.status_code == 409


async def test_get_my_clinic_as_admin(client, admin_user, clinic_a, test_settings):
    resp = await client.get(
        "/api/v1/clinics/me", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(clinic_a.id)


async def test_get_my_clinic_as_attendant(client, attendant_user, test_settings):
    resp = await client.get(
        "/api/v1/clinics/me", headers=auth_headers(attendant_user, test_settings)
    )
    assert resp.status_code == 200


async def test_get_my_clinic_as_professional(client, professional_user, test_settings):
    resp = await client.get(
        "/api/v1/clinics/me", headers=auth_headers(professional_user, test_settings)
    )
    assert resp.status_code == 200


async def test_get_my_clinic_as_superadmin_with_header(
    client, superadmin_user, clinic_a, test_settings
):
    resp = await client.get(
        "/api/v1/clinics/me",
        headers={
            **auth_headers(superadmin_user, test_settings),
            "X-Clinic-Id": str(clinic_a.id),
        },
    )
    # superadmin não tem role em [admin, attendant, professional] → 403
    assert resp.status_code == 403


async def test_get_my_clinic_as_superadmin_no_header_forbidden(
    client, superadmin_user, test_settings
):
    resp = await client.get(
        "/api/v1/clinics/me", headers=auth_headers(superadmin_user, test_settings)
    )
    assert resp.status_code == 403


async def test_patch_my_clinic_as_admin(client, admin_user, test_settings):
    resp = await client.patch(
        "/api/v1/clinics/me",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Nome Atualizado"},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Nome Atualizado"


async def test_patch_my_clinic_as_attendant_forbidden(
    client, attendant_user, test_settings
):
    resp = await client.patch(
        "/api/v1/clinics/me",
        headers=auth_headers(attendant_user, test_settings),
        json={"name": "Não pode"},
    )
    assert resp.status_code == 403
