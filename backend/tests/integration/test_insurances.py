"""Testes de integração: endpoints de convênios."""

from uuid import uuid4

import pytest

from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_list_insurances_as_admin(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/insurances", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    assert "items" in resp.json()


async def test_list_insurances_as_attendant(client, attendant_user, test_settings):
    resp = await client.get(
        "/api/v1/insurances", headers=auth_headers(attendant_user, test_settings)
    )
    assert resp.status_code == 200


async def test_list_insurances_professional_forbidden(client, professional_user, test_settings):
    resp = await client.get(
        "/api/v1/insurances", headers=auth_headers(professional_user, test_settings)
    )
    assert resp.status_code == 403


async def test_create_insurance(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Unimed-{uuid4().hex[:6]}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["isActive"] is True
    assert "id" in data


async def test_create_insurance_duplicate_409(client, admin_user, test_settings):
    name = f"Bradesco-{uuid4().hex[:6]}"
    r1 = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": name},
    )
    assert r1.status_code == 201
    r2 = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": name},
    )
    assert r2.status_code == 409
    assert "existingId" in r2.json()["error"]["details"]


async def test_create_insurance_attendant_forbidden(client, attendant_user, test_settings):
    resp = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(attendant_user, test_settings),
        json={"name": "Teste"},
    )
    assert resp.status_code == 403


async def test_get_insurance(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"SulAmérica-{uuid4().hex[:6]}"},
    )
    iid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/insurances/{iid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == iid


async def test_get_insurance_different_clinic_404(
    client, admin_user, admin_b, test_settings
):
    create = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_b, test_settings),
        json={"name": f"Amil-{uuid4().hex[:6]}"},
    )
    iid = create.json()["id"]
    resp = await client.get(
        f"/api/v1/insurances/{iid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 404


async def test_patch_insurance(client, admin_user, test_settings):
    create = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Porto-{uuid4().hex[:6]}"},
    )
    iid = create.json()["id"]
    new_name = f"Porto-Atualizado-{uuid4().hex[:4]}"
    resp = await client.patch(
        f"/api/v1/insurances/{iid}",
        headers=auth_headers(admin_user, test_settings),
        json={"name": new_name},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == new_name


async def test_delete_insurance_deactivates(client, db_session, admin_user, test_settings):
    from uuid import UUID

    from sqlalchemy import select

    from app.models.insurance import Insurance

    create = await client.post(
        "/api/v1/insurances",
        headers=auth_headers(admin_user, test_settings),
        json={"name": f"Golden-{uuid4().hex[:6]}"},
    )
    iid = create.json()["id"]
    resp = await client.delete(
        f"/api/v1/insurances/{iid}", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 204
    row = (
        await db_session.execute(select(Insurance).where(Insurance.id == UUID(iid)))
    ).scalar_one()
    assert row.is_active is False


async def test_delete_insurance_not_found(client, admin_user, test_settings):
    resp = await client.delete(
        f"/api/v1/insurances/{uuid4()}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404
