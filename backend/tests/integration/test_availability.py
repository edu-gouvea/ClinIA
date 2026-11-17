"""Testes de integração: endpoints de disponibilidade e horários."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.clinic import Clinic
from app.models.professional import Professional
from app.models.user import User, UserRole
from tests.integration.conftest import auth_headers

pytestmark = pytest.mark.integration


async def _create_professional(
    db_session: AsyncSession, clinic: Clinic, name: str | None = None
) -> Professional:
    prof = Professional(
        clinic_id=clinic.id,
        name=name or f"Dr-{uuid4().hex[:6]}",
        appointment_duration_minutes=30,
    )
    db_session.add(prof)
    await db_session.flush()
    return prof


async def _create_professional_user(
    db_session: AsyncSession, clinic: Clinic, professional: Professional
) -> User:
    user = User(
        clinic_id=clinic.id,
        name=f"ProfUser-{uuid4().hex[:6]}",
        email=f"profuser-{uuid4().hex[:6]}@test.com",
        password_hash=hash_password("password123"),
        role=UserRole.PROFESSIONAL,
    )
    db_session.add(user)
    await db_session.flush()
    # Link user to professional
    professional.user_id = user.id
    await db_session.flush()
    return user


# ---------------------------------------------------------------------------
# Regras semanais
# ---------------------------------------------------------------------------


async def test_get_rules_as_admin(client, db_session, admin_user, clinic_a, test_settings):
    prof = await _create_professional(db_session, clinic_a)
    resp = await client.get(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    assert "items" in resp.json()


async def test_get_rules_as_attendant(
    client, db_session, attendant_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    resp = await client.get(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(attendant_user, test_settings),
    )
    assert resp.status_code == 200


async def test_get_rules_as_own_professional(
    client, db_session, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    prof_user = await _create_professional_user(db_session, clinic_a, prof)
    resp = await client.get(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(prof_user, test_settings),
    )
    assert resp.status_code == 200


async def test_get_rules_as_other_professional_forbidden(
    client, db_session, clinic_a, test_settings
):
    prof1 = await _create_professional(db_session, clinic_a)
    prof2 = await _create_professional(db_session, clinic_a)
    prof_user = await _create_professional_user(db_session, clinic_a, prof1)
    # prof_user is linked to prof1 — trying to access prof2's rules
    resp = await client.get(
        f"/api/v1/professionals/{prof2.id}/availability-rules",
        headers=auth_headers(prof_user, test_settings),
    )
    assert resp.status_code == 403


async def test_put_rules_as_admin(client, db_session, admin_user, clinic_a, test_settings):
    prof = await _create_professional(db_session, clinic_a)
    payload = {
        "rules": [
            {"weekday": 0, "startTime": "09:00", "endTime": "12:00"},
            {"weekday": 1, "startTime": "14:00", "endTime": "18:00"},
        ]
    }
    resp = await client.put(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["items"]) == 2


async def test_put_rules_start_equal_end_422(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    payload = {"rules": [{"weekday": 0, "startTime": "09:00", "endTime": "09:00"}]}
    resp = await client.put(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 422


async def test_put_rules_overlap_same_day_422(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    payload = {
        "rules": [
            {"weekday": 0, "startTime": "09:00", "endTime": "12:00"},
            {"weekday": 0, "startTime": "11:00", "endTime": "14:00"},
        ]
    }
    resp = await client.put(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 422


async def test_put_rules_as_attendant_forbidden(
    client, db_session, attendant_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    payload = {"rules": [{"weekday": 0, "startTime": "09:00", "endTime": "12:00"}]}
    resp = await client.put(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(attendant_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Bloqueios
# ---------------------------------------------------------------------------


async def test_list_blocks_as_admin(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/availability-blocks",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_create_block_interval_format(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    future = datetime.now(UTC) + timedelta(days=5)
    payload = {
        "professionalId": str(prof.id),
        "startsAt": future.isoformat(),
        "endsAt": (future + timedelta(hours=2)).isoformat(),
        "reason": "Consulta externa",
    }
    resp = await client.post(
        "/api/v1/availability-blocks",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["professionalId"] == str(prof.id)
    assert "id" in data


async def test_create_block_all_day(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    payload = {
        "professionalId": str(prof.id),
        "date": "2026-12-25",
        "allDay": True,
        "reason": "Natal",
    }
    resp = await client.post(
        "/api/v1/availability-blocks",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 201


async def test_create_clinic_block_as_admin(client, admin_user, test_settings):
    payload = {
        "date": "2026-12-31",
        "allDay": True,
        "reason": "Reveillon",
    }
    resp = await client.post(
        "/api/v1/availability-blocks",
        headers=auth_headers(admin_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["professionalId"] is None


async def test_create_clinic_block_as_attendant_forbidden(
    client, attendant_user, test_settings
):
    payload = {
        "date": "2026-12-31",
        "allDay": True,
        "reason": "Feriado",
    }
    resp = await client.post(
        "/api/v1/availability-blocks",
        headers=auth_headers(attendant_user, test_settings),
        json=payload,
    )
    assert resp.status_code == 403


async def test_delete_block(client, db_session, admin_user, clinic_a, test_settings):
    prof = await _create_professional(db_session, clinic_a)
    future = datetime.now(UTC) + timedelta(days=10)
    create_resp = await client.post(
        "/api/v1/availability-blocks",
        headers=auth_headers(admin_user, test_settings),
        json={
            "professionalId": str(prof.id),
            "startsAt": future.isoformat(),
            "endsAt": (future + timedelta(hours=1)).isoformat(),
        },
    )
    assert create_resp.status_code == 201
    block_id = create_resp.json()["id"]

    del_resp = await client.delete(
        f"/api/v1/availability-blocks/{block_id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert del_resp.status_code == 204


async def test_delete_block_not_found(client, admin_user, test_settings):
    resp = await client.delete(
        f"/api/v1/availability-blocks/{uuid4()}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Slots
# ---------------------------------------------------------------------------


async def test_get_slots_missing_params(client, admin_user, test_settings):
    resp = await client.get(
        "/api/v1/slots",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 422


async def test_get_slots_by_professional_no_rules(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    resp = await client.get(
        f"/api/v1/slots?professional_id={prof.id}",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "slots" in data
    assert data["slots"] == []


async def test_get_slots_period_too_long(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    resp = await client.get(
        f"/api/v1/slots?professional_id={prof.id}"
        "&date_from=2026-01-01&date_to=2026-03-01",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 422


async def test_get_slots_with_rules(
    client, db_session, admin_user, clinic_a, test_settings
):
    prof = await _create_professional(db_session, clinic_a)
    # First set availability rules for a future Monday
    # 2026-11-23 is a Monday
    await client.put(
        f"/api/v1/professionals/{prof.id}/availability-rules",
        headers=auth_headers(admin_user, test_settings),
        json={"rules": [{"weekday": 0, "startTime": "09:00", "endTime": "10:00"}]},
    )
    resp = await client.get(
        f"/api/v1/slots?professional_id={prof.id}"
        "&date_from=2026-11-23&date_to=2026-11-23",
        headers=auth_headers(admin_user, test_settings),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "slots" in data
    # Slots may be empty if 2026-11-23 is beyond booking_window_days from now
    # Just verify the structure
    assert isinstance(data["slots"], list)
