"""Testes de integração: endpoints de usuários."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.audit import AuditLog
from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def test_list_users_as_admin(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/users", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data


async def test_list_users_as_attendant_forbidden(client, attendant_user, test_settings):
    resp = await client.get(
        "/api/v1/users", headers=auth_headers(attendant_user, test_settings)
    )
    assert resp.status_code == 403


async def test_create_user(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/users",
        headers=auth_headers(admin_user, test_settings),
        json={
            "name": "Novo Atendente",
            "email": f"novo-{uuid4().hex[:6]}@test.com",
            "password": "senha1234",
            "role": "attendant",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["role"] == "attendant"
    assert "passwordHash" not in data


async def test_create_user_superadmin_forbidden(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/users",
        headers=auth_headers(admin_user, test_settings),
        json={
            "name": "Super",
            "email": "super2@test.com",
            "password": "senha1234",
            "role": "superadmin",
        },
    )
    assert resp.status_code == 422


async def test_create_user_duplicate_email(client, admin_user, test_settings):
    email = f"dup-{uuid4().hex[:6]}@test.com"
    payload = {"name": "User", "email": email, "password": "senha1234", "role": "attendant"}
    r1 = await client.post(
        "/api/v1/users", headers=auth_headers(admin_user, test_settings), json=payload
    )
    assert r1.status_code == 201
    r2 = await client.post(
        "/api/v1/users", headers=auth_headers(admin_user, test_settings), json=payload
    )
    assert r2.status_code == 409


async def test_get_user_as_admin(client, admin_user, attendant_user, test_settings):
    resp = await client.get(
        f"/api/v1/users/{attendant_user.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200


async def test_get_user_different_clinic_returns_404(
    client, admin_user, admin_b, test_settings
):
    """Admin da clínica A não vê usuário da clínica B."""
    resp = await client.get(
        f"/api/v1/users/{admin_b.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


async def test_get_own_user(client, attendant_user, test_settings):
    resp = await client.get(
        f"/api/v1/users/{attendant_user.id}",
        headers=auth_headers(attendant_user, test_settings),
    )
    assert resp.status_code == 200


async def test_patch_user(client, admin_user, attendant_user, test_settings):
    resp = await client.patch(
        f"/api/v1/users/{attendant_user.id}",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Nome Atualizado"},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Nome Atualizado"


async def test_delete_user(client, db_session, admin_user, attendant_user, test_settings):
    resp = await client.delete(
        f"/api/v1/users/{attendant_user.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 204
    await db_session.refresh(attendant_user)
    assert attendant_user.is_active is False


async def test_delete_self_forbidden(client, admin_user, test_settings):
    resp = await client.delete(
        f"/api/v1/users/{admin_user.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 422


async def test_audit_recorded_on_create_user(
    client, db_session, admin_user, test_settings
):
    email = f"audit-{uuid4().hex[:6]}@test.com"
    resp = await client.post(
        "/api/v1/users",
        headers=auth_headers(admin_user, test_settings),
        json={"name": "Audit User", "email": email, "password": "senha1234", "role": "attendant"},
    )
    assert resp.status_code == 201
    new_id = resp.json()["id"]
    from uuid import UUID

    result = await db_session.execute(
        select(AuditLog).where(
            AuditLog.action == "user.created",
            AuditLog.entity_id == UUID(new_id),
        )
    )
    log = result.scalar_one_or_none()
    assert log is not None
    assert "password" not in str(log.data)
