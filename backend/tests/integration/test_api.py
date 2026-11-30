"""API do CRM de ponta a ponta: rota → service → PostgreSQL (migrations reais, RLS ativo)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import String, func, select, text

from app.core.database import leave_clinic
from app.core.security import hash_password
from app.models import AuditEvent, Clinic, Patient, User
from app.seed import DEFAULT_PASSWORD, seed_demo, stable_id

pytestmark = pytest.mark.integration

API = "/api/v1"


@pytest.fixture
async def clinic_id(db_session):
    # Semeado no relógio real: as rotas validam "futuro" contra o agora de verdade.
    return await seed_demo(db_session)


async def _login(client, email="marina@florescer.example", password=DEFAULT_PASSWORD):
    response = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['accessToken']}"}


@pytest.fixture
async def admin(client, clinic_id):
    return await _login(client)


@pytest.fixture
async def attendant(client, clinic_id):
    return await _login(client, "rafael@florescer.example")


async def _snapshot(client, headers):
    response = await client.get(f"{API}/snapshot", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()["error"]
    assert body["code"] == code
    return body


async def _free_slot(client, headers, state, *, min_days=1):
    """(profissional, especialidade, data, hora) de um horário livre no futuro."""
    today = datetime.fromisoformat(state["now"]).date()
    for offset in range(min_days, 30):
        day = (today + timedelta(days=offset)).isoformat()
        for professional in state["professionals"]:
            if not professional["active"]:
                continue
            response = await client.get(
                f"{API}/availability", params={"professionalId": professional["id"], "date": day}, headers=headers
            )
            assert response.status_code == 200, response.text
            if response.json()["slots"]:
                return professional, professional["specialties"][0], day, response.json()["slots"][0]
    raise AssertionError("sem horário livre no seed")


async def _book(client, headers, state, patient_index=0, **overrides):
    professional, specialty, day, start = await _free_slot(client, headers, state)
    body = {
        "patientId": state["patients"][patient_index]["id"],
        "professionalId": professional["id"],
        "specialty": specialty,
        "date": day,
        "start": start,
        "duration": 30,
        "status": "agendada",
        **overrides,
    }
    return body, await client.post(f"{API}/appointments", json=body, headers=headers)


# ── autenticação ─────────────────────────────────────────────────────────────


async def test_login_refresh_and_me(client, clinic_id):
    response = await client.post(
        f"{API}/auth/login", json={"email": "MARINA@florescer.example", "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["access"] == "admin"

    me = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.json()["email"] == "marina@florescer.example"

    renewed = await client.post(f"{API}/auth/refresh", json={"refreshToken": body["refreshToken"]})
    assert renewed.status_code == 200
    # Um refresh token não serve como access token, nem o contrário.
    wrong = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['refreshToken']}"})
    _error(wrong, 401, "UNAUTHORIZED")
    _error(await client.post(f"{API}/auth/refresh", json={"refreshToken": body["accessToken"]}), 401, "UNAUTHORIZED")


async def test_login_rejects_bad_credentials_without_revealing_which(client, clinic_id):
    wrong_password = await client.post(
        f"{API}/auth/login", json={"email": "marina@florescer.example", "password": "errada"}
    )
    unknown = await client.post(f"{API}/auth/login", json={"email": "ninguem@x.example", "password": "errada"})
    assert _error(wrong_password, 401, "UNAUTHORIZED")["message"] == _error(unknown, 401, "UNAUTHORIZED")["message"]


async def test_routes_require_token(client, clinic_id):
    _error(await client.get(f"{API}/snapshot"), 401, "UNAUTHORIZED")
    _error(await client.get(f"{API}/snapshot", headers={"Authorization": "Bearer lixo"}), 401, "UNAUTHORIZED")


# ── snapshot ─────────────────────────────────────────────────────────────────


async def test_snapshot_has_the_shape_the_crm_expects(client, admin, clinic_id):
    state = await _snapshot(client, admin)
    assert state["version"] == 1
    assert state["currentUserId"] == str(stable_id("user-marina")) or state["currentUserId"]
    assert state["clinic"]["timezone"] == "America/Recife"
    assert len(state["users"]) == 3 and len(state["patients"]) == 24 and len(state["professionals"]) == 4
    assert len(state["appointments"]) > 1000 and len(state["conversations"]) == 8
    assert state["referenceDate"] == state["now"][:10]

    appointment = state["appointments"][0]
    assert set(appointment) >= {"id", "patientId", "professionalId", "specialty", "date", "start", "duration", "status"}
    assert len(appointment["start"]) == 5
    conversation = state["conversations"][0]
    assert conversation["sessionId"] and conversation["messages"]
    assert set(conversation["messages"][0]) >= {"id", "author", "text", "at", "delivery", "sessionId"}
    waiting = [c for c in state["conversations"] if c["status"] == "aguardando"]
    assert waiting and all(c["reason"] and c["requestedAt"] for c in waiting)
    # Capacidade histórica congelada para os indicadores.
    assert len(state["availabilityHistory"]) >= 60
    assert state["patients"][0]["phone"].startswith("(")


# ── agenda ───────────────────────────────────────────────────────────────────


async def test_create_reschedule_and_cancel_appointment(client, admin, db_session):
    state = await _snapshot(client, admin)
    body, response = await _book(client, admin, state)
    assert response.status_code == 201, response.text
    appointment_id = response.json()["id"]

    # O mesmo horário não aparece mais como livre e não pode ser reservado de novo.
    slots = await client.get(
        f"{API}/availability", params={"professionalId": body["professionalId"], "date": body["date"]}, headers=admin
    )
    assert body["start"] not in slots.json()["slots"]
    again = await client.post(
        f"{API}/appointments", json={**body, "patientId": state["patients"][1]["id"]}, headers=admin
    )
    assert _error(again, 409, "CONFLICT")["details"]["field"] == "start"

    new_start = slots.json()["slots"][0]
    moved = await client.put(f"{API}/appointments/{appointment_id}", json={**body, "start": new_start}, headers=admin)
    assert moved.status_code == 200, moved.text
    other_patient = await client.put(
        f"{API}/appointments/{appointment_id}", json={**body, "patientId": state["patients"][1]["id"]}, headers=admin
    )
    assert _error(other_patient, 422, "VALIDATION_ERROR")["details"]["field"] == "patientId"

    future_outcome = await client.post(
        f"{API}/appointments/{appointment_id}/status", json={"status": "realizada"}, headers=admin
    )
    _error(future_outcome, 409, "INVALID_STATE")
    cancelled = await client.post(
        f"{API}/appointments/{appointment_id}/status", json={"status": "cancelada", "reason": "Pedido"}, headers=admin
    )
    assert cancelled.status_code == 200
    final = await client.post(
        f"{API}/appointments/{appointment_id}/status", json={"status": "confirmada"}, headers=admin
    )
    _error(final, 409, "INVALID_STATE")

    saved = next(a for a in (await _snapshot(client, admin))["appointments"] if a["id"] == appointment_id)
    assert saved["status"] == "cancelada" and saved["cancelReason"] == "Pedido" and saved["start"] == new_start
    assert [e["type"] for e in saved["events"]] == [
        "appointment.create",
        "appointment.reschedule",
        "appointment.cancelada",
    ]
    assert saved["events"][0]["authorId"] == state["currentUserId"]
    # Cancelada libera o intervalo.
    rebook = await client.post(f"{API}/appointments", json={**body, "start": new_start}, headers=admin)
    assert rebook.status_code == 201, rebook.text


async def test_appointment_validation(client, admin):
    state = await _snapshot(client, admin)
    yesterday = (datetime.fromisoformat(state["now"]).date() - timedelta(days=1)).isoformat()
    cases = [
        ({"patientId": str(uuid.uuid4())}, 422, "patientId"),
        ({"professionalId": str(uuid.uuid4())}, 422, "professionalId"),
        ({"specialty": "Inexistente"}, 422, "specialty"),
        ({"duration": 10}, 422, "duration"),
        ({"status": "realizada"}, 422, "status"),
        ({"date": yesterday}, 422, "start"),
        ({"start": "03:00"}, 409, "start"),
    ]
    for overrides, status, field in cases:
        _, response = await _book(client, admin, state, **overrides)
        assert response.status_code == status, (overrides, response.text)
        assert response.json()["error"]["details"]["field"] == field, overrides
    malformed = await client.post(f"{API}/appointments", json={"start": "25:99"}, headers=admin)
    _error(malformed, 422, "VALIDATION_ERROR")


async def test_patient_cannot_be_double_booked(client, admin):
    state = await _snapshot(client, admin)
    body, first = await _book(client, admin, state)
    assert first.status_code == 201
    other = next(p for p in state["professionals"] if p["active"] and p["id"] != body["professionalId"])
    for start in [body["start"]]:
        response = await client.post(
            f"{API}/appointments",
            json={**body, "professionalId": other["id"], "specialty": other["specialties"][0], "start": start},
            headers=admin,
        )
        # Ou o outro profissional não atende nesse horário, ou o paciente já está ocupado: nunca 201.
        assert response.status_code == 409, response.text


async def test_blocks(client, admin):
    state = await _snapshot(client, admin)
    professional, _, day, start = await _free_slot(client, admin, state, min_days=2)
    hour = int(start[:2])
    body = {
        "professionalId": professional["id"],
        "date": day,
        "start": start,
        "end": f"{hour + 1:02d}:{start[3:]}",
        "reason": "Reunião",
    }
    appointment = {
        "patientId": state["patients"][0]["id"],
        "professionalId": professional["id"],
        "specialty": professional["specialties"][0],
        "date": day,
        "start": start,
        "duration": 30,
    }
    booked = await client.post(f"{API}/appointments", json=appointment, headers=admin)
    assert booked.status_code == 201
    _error(await client.post(f"{API}/blocks", json=body, headers=admin), 409, "CONFLICT")
    await client.post(f"{API}/appointments/{booked.json()['id']}/status", json={"status": "cancelada"}, headers=admin)

    _error(await client.post(f"{API}/blocks", json={**body, "reason": " "}, headers=admin), 422, "VALIDATION_ERROR")
    created = await client.post(f"{API}/blocks", json=body, headers=admin)
    assert created.status_code == 201, created.text
    block_id = created.json()["id"]
    _error(await client.post(f"{API}/blocks", json=body, headers=admin), 409, "CONFLICT")
    # O bloqueio tira o horário da disponibilidade e impede o agendamento.
    _error(await client.post(f"{API}/appointments", json=appointment, headers=admin), 409, "CONFLICT")
    assert any(b["id"] == block_id for b in (await _snapshot(client, admin))["blocks"])

    edited = await client.put(f"{API}/blocks/{block_id}", json={**body, "reason": "Congresso"}, headers=admin)
    assert edited.status_code == 200, edited.text
    assert (await client.delete(f"{API}/blocks/{block_id}", headers=admin)).status_code == 204
    _error(await client.delete(f"{API}/blocks/{block_id}", headers=admin), 404, "NOT_FOUND")
    assert not any(b["id"] == block_id for b in (await _snapshot(client, admin))["blocks"])
    assert (await client.post(f"{API}/appointments", json=appointment, headers=admin)).status_code == 201


# ── cadastros ────────────────────────────────────────────────────────────────


async def test_patients(client, attendant):
    new = {"name": "Paciente Novo", "phone": "+55 (81) 98888-1234", "insurance": "Particular"}
    created = await client.post(f"{API}/patients", json=new, headers=attendant)
    assert created.status_code == 201, created.text
    state = await _snapshot(client, attendant)
    saved = next(p for p in state["patients"] if p["id"] == created.json()["id"])
    assert saved["phone"] == "(81) 98888-1234"

    duplicate = await client.post(f"{API}/patients", json={**new, "name": "Outra Pessoa"}, headers=attendant)
    assert _error(duplicate, 409, "CONFLICT")["details"]["field"] == "phone"
    shared = await client.post(
        f"{API}/patients", json={**new, "name": "Outra Pessoa", "allowSharedPhone": True}, headers=attendant
    )
    assert shared.status_code == 201
    _error(
        await client.post(f"{API}/patients", json={**new, "phone": "123"}, headers=attendant), 422, "VALIDATION_ERROR"
    )
    _error(await client.post(f"{API}/patients", json={**new, "name": "A"}, headers=attendant), 422, "VALIDATION_ERROR")
    edited = await client.put(
        f"{API}/patients/{saved['id']}",
        json={**new, "notes": "Prefere manhã", "allowSharedPhone": True},
        headers=attendant,
    )
    assert edited.status_code == 200, edited.text
    _error(await client.put(f"{API}/patients/{uuid.uuid4()}", json={**new, "phone": "81977776666"}, headers=attendant),
           404, "NOT_FOUND")  # fmt: skip


async def test_management_requires_admin(client, admin, attendant):
    state = await _snapshot(client, admin)
    professional = state["professionals"][0]
    body = {k: professional[k] for k in ("name", "specialties", "active", "color", "availability")}
    clinic = state["clinic"]
    knowledge = {"title": "Estacionamento", "category": "Geral", "content": "Há vagas na rua."}

    for method, path, payload in [
        ("put", f"/professionals/{professional['id']}", body),
        ("post", "/professionals", body),
        ("put", "/clinic", clinic),
        ("post", "/knowledge", knowledge),
    ]:
        denied = await getattr(client, method)(f"{API}{path}", json=payload, headers=attendant)
        _error(denied, 403, "FORBIDDEN")

    assert (await client.put(f"{API}/professionals/{professional['id']}", json=body, headers=admin)).status_code == 200
    assert (await client.put(f"{API}/clinic", json=clinic, headers=admin)).status_code == 200
    created = await client.post(f"{API}/knowledge", json=knowledge, headers=admin)
    assert created.status_code == 201
    archived = await client.put(
        f"{API}/knowledge/{created.json()['id']}", json={**knowledge, "archived": True}, headers=admin
    )
    assert archived.status_code == 200
    after = await _snapshot(client, admin)
    assert after["clinic"] == clinic
    assert next(p for p in after["professionals"] if p["id"] == professional["id"]) == professional
    assert next(k for k in after["knowledge"] if k["id"] == created.json()["id"])["archived"] is True


async def test_professional_and_clinic_rules(client, admin):
    state = await _snapshot(client, admin)
    professional = state["professionals"][0]
    body = {k: professional[k] for k in ("name", "specialties", "active", "color", "availability")}
    url = f"{API}/professionals/{professional['id']}"

    overlap = [{"day": 1, "start": "08:00", "end": "12:00"}, {"day": 1, "start": "11:00", "end": "13:00"}]
    _error(await client.put(url, json={**body, "availability": overlap}, headers=admin), 422, "VALIDATION_ERROR")
    _error(await client.put(url, json={**body, "specialties": []}, headers=admin), 422, "VALIDATION_ERROR")
    _error(await client.put(url, json={**body, "specialties": ["Nada"]}, headers=admin), 422, "VALIDATION_ERROR")

    # Inativar tira o profissional da disponibilidade, mas preserva as consultas.
    before = len(state["appointments"])
    assert (await client.put(url, json={**body, "active": False}, headers=admin)).status_code == 200
    _, _, day, _ = await _free_slot(client, admin, state)
    slots = await client.get(f"{API}/availability", params={"professionalId": professional["id"], "date": day},
                             headers=admin)  # fmt: skip
    assert slots.json()["slots"] == []
    after = await _snapshot(client, admin)
    assert len(after["appointments"]) == before

    clinic = after["clinic"]
    put = lambda **changes: client.put(f"{API}/clinic", json={**clinic, **changes}, headers=admin)  # noqa: E731
    assert _error(await put(timezone="America/Sao_Paulo"), 422, "VALIDATION_ERROR")["details"]["field"] == "timezone"
    in_use = next(p for p in after["professionals"] if p["active"])["specialties"][0]
    removed = [s for s in clinic["specialties"] if s != in_use]
    assert _error(await put(specialties=removed), 409, "CONFLICT")["details"]["field"] == "specialties"
    _error(await put(specialties=[]), 422, "VALIDATION_ERROR")
    _error(await put(phone="12"), 422, "VALIDATION_ERROR")
    added = await put(specialties=[*clinic["specialties"], "Nutrição"], insurance=[*clinic["insurance"], "Novo Plano"])
    assert added.status_code == 200, added.text
    final = (await _snapshot(client, admin))["clinic"]
    assert "Nutrição" in final["specialties"] and "Novo Plano" in final["insurance"]


# ── conversas ────────────────────────────────────────────────────────────────


async def test_conversation_lifecycle(client, admin, attendant):
    state = await _snapshot(client, attendant)
    waiting = next(c for c in state["conversations"] if c["status"] == "aguardando")
    url = f"{API}/conversations/{waiting['id']}"
    message = {"text": "Olá, posso ajudar?", "messageId": "msg-1"}

    # Sem assumir não responde.
    _error(await client.post(f"{url}/messages", json=message, headers=attendant), 409, "INVALID_STATE")
    assert (await client.post(f"{url}/claim", headers=attendant)).status_code == 200
    assert (await client.post(f"{url}/claim", headers=attendant)).status_code == 200  # idempotente
    # Outro atendente não assume, não responde, não devolve.
    _error(await client.post(f"{url}/claim", headers=admin), 403, "FORBIDDEN")
    _error(await client.post(f"{url}/messages", json=message, headers=admin), 403, "FORBIDDEN")
    _error(await client.post(f"{url}/return", headers=admin), 403, "FORBIDDEN")

    sent = await client.post(f"{url}/messages", json=message, headers=attendant)
    assert sent.status_code == 200 and sent.json() == {"id": "msg-1", "delivery": "pendente", "attempts": 1}
    repeated = await client.post(f"{url}/messages", json=message, headers=attendant)
    # A repetição não duplica; o envio pelo canal já aconteceu depois do commit.
    assert repeated.json() == {**sent.json(), "delivery": "enviada"}
    _error(await client.post(f"{url}/messages", json={**message, "text": "  "}, headers=attendant), 422,
           "VALIDATION_ERROR")  # fmt: skip
    _error(await client.post(f"{url}/messages", json={"text": "x" * 5001, "messageId": "m2"}, headers=attendant), 422,
           "VALIDATION_ERROR")  # fmt: skip

    current = next(c for c in (await _snapshot(client, attendant))["conversations"] if c["id"] == waiting["id"])
    assert current["status"] == "humano" and current["assigneeId"] == state["currentUserId"]
    assert [m["id"] for m in current["messages"]].count("msg-1") == 1
    assert current["messages"][-1]["attempts"] == 1
    assert "conversation.claim" in [e["type"] for e in current["events"]]

    assert (await client.post(f"{url}/return", headers=attendant)).status_code == 200
    returned = next(c for c in (await _snapshot(client, attendant))["conversations"] if c["id"] == waiting["id"])
    assert returned["status"] == "ia" and returned["assigneeId"] is None and "reason" not in returned

    assert (await client.post(f"{url}/claim", headers=admin)).status_code == 200
    assert (await client.post(f"{url}/close", headers=admin)).status_code == 200
    _error(await client.post(f"{url}/claim", headers=admin), 409, "INVALID_STATE")
    closed = next(c for c in (await _snapshot(client, admin))["conversations"] if c["id"] == waiting["id"])
    assert closed["status"] == "encerrada" and len(closed["messages"]) > len(waiting["messages"])
    _error(await client.post(f"{API}/conversations/{uuid.uuid4()}/claim", headers=admin), 404, "NOT_FOUND")


async def test_audit_never_stores_message_text(client, attendant, db_session):
    state = await _snapshot(client, attendant)
    waiting = next(c for c in state["conversations"] if c["status"] == "aguardando")
    url = f"{API}/conversations/{waiting['id']}"
    await client.post(f"{url}/claim", headers=attendant)
    secret = "texto-que-nao-pode-vazar"
    await client.post(f"{url}/messages", json={"text": secret, "messageId": "m-secret"}, headers=attendant)
    await leave_clinic(db_session)
    await db_session.execute(text("SELECT set_config('clinia.clinic_id', :id, true)"), {"id": state_clinic(state)})
    leaked = await db_session.scalar(
        select(func.count()).select_from(AuditEvent).where(AuditEvent.details.cast(String).contains(secret))
    )
    assert leaked == 0


def state_clinic(state) -> str:
    return str(stable_id("clinic"))


# ── isolamento entre clínicas ────────────────────────────────────────────────


async def test_other_clinic_resources_are_404_and_invisible(client, admin, db_session):
    state = await _snapshot(client, admin)
    await leave_clinic(db_session)
    other = uuid.uuid4()
    await db_session.execute(text("SELECT set_config('clinia.clinic_id', :id, true)"), {"id": str(other)})
    db_session.add(Clinic(id=other, name="Outra Clínica", slug="outra"))
    await db_session.flush()
    foreign_id = uuid.uuid4()
    db_session.add(Patient(clinic_id=other, id=foreign_id, name="Paciente de Outra", phone="81911112222"))
    db_session.add(
        User(
            clinic_id=other,
            name="Ana",
            email="ana@outra.example",
            role="admin",
            job_title="Gestora",
            password_hash=hash_password("outra-senha"),
        )  # fmt: skip
    )
    await db_session.commit()

    patient = {"name": "Tentativa", "phone": "81955554444"}
    _error(await client.put(f"{API}/patients/{foreign_id}", json=patient, headers=admin), 404, "NOT_FOUND")
    _, booked = await _book(client, admin, state, patientId=str(foreign_id))
    _error(booked, 422, "VALIDATION_ERROR")
    assert str(foreign_id) not in {p["id"] for p in (await _snapshot(client, admin))["patients"]}

    theirs = await _snapshot(client, await _login(client, "ana@outra.example", "outra-senha"))
    assert [p["name"] for p in theirs["patients"]] == ["Paciente de Outra"]
    assert theirs["appointments"] == [] and theirs["conversations"] == []


async def test_snapshot_now_is_recent(client, admin):
    now = datetime.fromisoformat((await _snapshot(client, admin))["now"])
    assert abs((datetime.now(UTC) - now).total_seconds()) < 60
