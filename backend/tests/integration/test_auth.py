"""Testes de integração: autenticação."""

import pytest
from sqlalchemy import select

from app.models.audit import AuditLog
from tests.integration.conftest import TEST_PASSWORD, auth_headers, make_token

pytestmark = pytest.mark.integration


async def test_login_success(client, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": admin_user.email, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "accessToken" in data
    assert "refreshToken" in data
    assert data["user"]["email"] == admin_user.email


async def test_login_wrong_password(client, admin_user):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": admin_user.email, "password": "wrong-pass"},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"


async def test_login_nonexistent_email(client):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@nowhere.com", "password": "pass"},
    )
    assert resp.status_code == 401


async def test_login_inactive_user(client, db_session, admin_user):
    admin_user.is_active = False
    await db_session.flush()
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": admin_user.email, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 403


async def test_refresh_token(client, admin_user, test_settings):
    refresh = make_token(admin_user, test_settings, token_type="refresh")
    resp = await client.post("/api/v1/auth/refresh", json={"refreshToken": refresh})
    assert resp.status_code == 200
    data = resp.json()
    assert "accessToken" in data


async def test_refresh_with_access_token_fails(client, admin_user, test_settings):
    access = make_token(admin_user, test_settings, token_type="access")
    resp = await client.post("/api/v1/auth/refresh", json={"refreshToken": access})
    assert resp.status_code == 401


async def test_me_success(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/auth/me", headers=auth_headers(admin_user, test_settings)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == admin_user.email
    assert data["role"] == "admin"


async def test_me_no_token(client):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


async def test_me_expired_token(client, admin_user, test_settings):
    token = make_token(admin_user, test_settings, token_type="expired")
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 401


async def test_me_inactive_user(client, db_session, admin_user, test_settings):
    token = make_token(admin_user, test_settings)
    admin_user.is_active = False
    await db_session.flush()
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403


async def test_audit_recorded_on_login(client, db_session, admin_user, test_settings):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": admin_user.email, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200
    result = await db_session.execute(
        select(AuditLog).where(
            AuditLog.action == "login.ok",
            AuditLog.entity_id == admin_user.id,
        )
    )
    log = result.scalar_one_or_none()
    assert log is not None
    assert log.clinic_id == admin_user.clinic_id


async def test_audit_not_recorded_for_superadmin_login(
    client, db_session, superadmin_user
):
    """Superadmin não tem clinic_id — auditoria é pulada."""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": superadmin_user.email, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200
    result = await db_session.execute(
        select(AuditLog).where(AuditLog.entity_id == superadmin_user.id)
    )
    assert result.scalar_one_or_none() is None
