"""Rotas de pacientes."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.models.professional import Professional
from app.models.user import User, UserRole
from app.repositories.appointment import appointment_repo
from app.repositories.patient import patient_repo
from app.schemas.appointment import AppointmentOut
from app.schemas.base import APISchema
from app.schemas.patient import PatientCreate, PatientOut, PatientUpdate
from app.services import audit

router = APIRouter(tags=["patients"])

_STAFF = (UserRole.ADMIN, UserRole.ATTENDANT)


class PaginatedPatients(APISchema):
    items: list[PatientOut]
    total: int
    page: int
    page_size: int


class PaginatedAppointments(APISchema):
    items: list[AppointmentOut]
    total: int
    page: int
    page_size: int


def _appt_to_out(appt, patient_name: str, profs_map: dict) -> AppointmentOut:
    base = {col.key: getattr(appt, col.key) for col in appt.__table__.columns}
    base["patient_name"] = patient_name
    base["professional_name"] = profs_map.get(appt.professional_id, "")
    base["rescheduled_from"] = None
    return AppointmentOut.model_validate(base)


@router.get("/patients", response_model=PaginatedPatients)
async def list_patients(
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedPatients:
    items, total = await patient_repo.search(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        q=q,
        page=page,
        page_size=page_size,
    )
    return PaginatedPatients(
        items=[PatientOut.model_validate(p) for p in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/patients", response_model=PatientOut, status_code=201)
async def create_patient(
    body: PatientCreate,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PatientOut:
    clinic_id = user.clinic_id
    existing = await patient_repo.get_by_phone(session, body.phone, clinic_id)  # type: ignore[arg-type]
    if existing is not None:
        raise ConflictError(
            "Telefone já cadastrado.",
            details={"existingId": str(existing.id)},
        )

    data = body.model_dump()
    data["clinic_id"] = clinic_id
    patient = await patient_repo.create(session, data)

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="patient.created",
        entity_type="patient",
        entity_id=patient.id,
        data={"name": patient.name},
    )
    return PatientOut.model_validate(patient)


@router.get("/patients/{patient_id}", response_model=PatientOut)
async def get_patient(
    patient_id: uuid.UUID,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PatientOut:
    patient = await patient_repo.get(
        session, id=patient_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if patient is None:
        raise NotFoundError()
    return PatientOut.model_validate(patient)


@router.patch("/patients/{patient_id}", response_model=PatientOut)
async def update_patient(
    patient_id: uuid.UUID,
    body: PatientUpdate,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PatientOut:
    patient = await patient_repo.get(
        session, id=patient_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if patient is None:
        raise NotFoundError()

    update_data = body.model_dump(exclude_unset=True)

    if "phone" in update_data and update_data["phone"] is not None:
        existing = await patient_repo.get_by_phone(
            session, update_data["phone"], user.clinic_id  # type: ignore[arg-type]
        )
        if existing is not None and existing.id != patient_id:
            raise ConflictError(
                "Telefone já cadastrado.",
                details={"existingId": str(existing.id)},
            )

    for k, v in update_data.items():
        setattr(patient, k, v)
    if update_data:
        await session.flush()
        await audit.record(
            session,
            clinic_id=user.clinic_id,
            actor_type="user",
            actor_user_id=user.id,
            action="patient.updated",
            entity_type="patient",
            entity_id=patient_id,
            data={k: str(v) for k, v in update_data.items() if k not in ("email",)},
        )
    return PatientOut.model_validate(patient)


@router.get("/patients/{patient_id}/appointments", response_model=PaginatedAppointments)
async def list_patient_appointments(
    patient_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedAppointments:
    patient = await patient_repo.get(
        session, id=patient_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if patient is None:
        raise NotFoundError()

    appts, total = await appointment_repo.list_with_filters(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        patient_id=patient_id,
        status=status,
    )

    prof_ids = {a.professional_id for a in appts}
    profs_map: dict = {}
    if prof_ids:
        rows = (
            await session.execute(
                select(Professional).where(Professional.id.in_(prof_ids))
            )
        ).scalars().all()
        profs_map = {p.id: p.name for p in rows}

    items = [_appt_to_out(a, patient.name, profs_map) for a in appts]
    return PaginatedAppointments(items=items, total=total, page=page, page_size=page_size)
