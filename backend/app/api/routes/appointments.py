"""Rotas de agendamentos."""

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import NotFoundError
from app.models.appointment import Appointment, AppointmentSource
from app.models.clinic import Clinic
from app.models.patient import Patient
from app.models.professional import Professional
from app.models.user import User, UserRole
from app.repositories.appointment import appointment_repo
from app.schemas.appointment import ActionNotes, ActionReason, AppointmentCreate, AppointmentOut
from app.schemas.base import APISchema
from app.schemas.clinic import ClinicSettingsSchema
from app.services.scheduling.appointment_service import (
    cancel_appointment,
    complete_appointment,
    confirm_appointment,
    create_appointment,
    no_show_appointment,
    reject_appointment,
    reschedule_appointment,
)

router = APIRouter(tags=["appointments"])

_STAFF = (UserRole.ADMIN, UserRole.ATTENDANT)
_ALL_STAFF = (UserRole.ADMIN, UserRole.ATTENDANT, UserRole.PROFESSIONAL)


class PaginatedAppointments(APISchema):
    items: list[AppointmentOut]
    total: int
    page: int
    page_size: int


def _appt_to_out(
    appt: Appointment,
    patients_map: dict,
    profs_map: dict,
) -> AppointmentOut:
    base = {col.key: getattr(appt, col.key) for col in appt.__table__.columns}
    base["patient_name"] = patients_map.get(appt.patient_id, "")
    base["professional_name"] = profs_map.get(appt.professional_id, "")
    if appt.rescheduled_from is not None:
        rf = appt.rescheduled_from
        base["rescheduled_from"] = {
            "starts_at": rf.starts_at,
            "ends_at": rf.ends_at,
            "professional_name": profs_map.get(rf.professional_id, ""),
        }
    else:
        base["rescheduled_from"] = None
    return AppointmentOut.model_validate(base)


async def _get_clinic_settings(
    session: AsyncSession, clinic_id: uuid.UUID
) -> tuple[Clinic, ClinicSettingsSchema]:
    clinic = await session.get(Clinic, clinic_id)
    if clinic is None:
        raise NotFoundError("Clínica não encontrada.")
    settings = ClinicSettingsSchema.model_validate(clinic.settings)
    return clinic, settings


async def _get_linked_professional(session: AsyncSession, user: User) -> Professional | None:
    result = await session.execute(
        select(Professional).where(
            Professional.user_id == user.id,
            Professional.clinic_id == user.clinic_id,
        )
    )
    return result.scalar_one_or_none()


async def _enrich_appointments(
    session: AsyncSession, appts: list[Appointment]
) -> tuple[dict, dict]:
    patient_ids = {a.patient_id for a in appts}
    prof_ids = {a.professional_id for a in appts}

    patients_map: dict = {}
    if patient_ids:
        rows = (
            await session.execute(select(Patient).where(Patient.id.in_(patient_ids)))
        ).scalars().all()
        patients_map = {p.id: p.name for p in rows}

    profs_map: dict = {}
    if prof_ids:
        rows = (
            await session.execute(select(Professional).where(Professional.id.in_(prof_ids)))
        ).scalars().all()
        profs_map = {p.id: p.name for p in rows}

    return patients_map, profs_map


@router.get("/appointments", response_model=PaginatedAppointments)
async def list_appointments(
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    professional_id: uuid.UUID | None = Query(None),
    specialty_id: uuid.UUID | None = Query(None),
    patient_id: uuid.UUID | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = require_roles(*_ALL_STAFF),
    session: AsyncSession = Depends(get_db),
) -> PaginatedAppointments:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]

    date_from_dt = (
        datetime(date_from.year, date_from.month, date_from.day, tzinfo=UTC) if date_from else None
    )
    date_to_dt = (
        datetime(date_to.year, date_to.month, date_to.day, 23, 59, 59, tzinfo=UTC)
        if date_to
        else None
    )

    effective_prof_id = professional_id
    if user.role == UserRole.PROFESSIONAL:
        linked = await _get_linked_professional(session, user)
        if linked is None:
            return PaginatedAppointments(items=[], total=0, page=page, page_size=page_size)
        effective_prof_id = linked.id

    appts, total = await appointment_repo.list_with_filters(
        session,
        clinic_id=clinic_id,
        page=page,
        page_size=page_size,
        date_from=date_from_dt,
        date_to=date_to_dt,
        professional_id=effective_prof_id,
        specialty_id=specialty_id,
        patient_id=patient_id,
        status=status,
    )

    patients_map, profs_map = await _enrich_appointments(session, appts)
    items = [_appt_to_out(a, patients_map, profs_map) for a in appts]
    return PaginatedAppointments(items=items, total=total, page=page, page_size=page_size)


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
async def create_appointment_route(
    body: AppointmentCreate,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]
    clinic, settings = await _get_clinic_settings(session, clinic_id)

    appt = await create_appointment(
        session,
        clinic_id=clinic_id,
        actor_user_id=user.id,
        source=AppointmentSource.DASHBOARD,
        data=body,
        clinic_timezone=clinic.timezone,
        min_booking_notice_hours=settings.min_booking_notice_hours,
        booking_window_days=settings.booking_window_days,
    )

    patients_map, profs_map = await _enrich_appointments(session, [appt])
    return _appt_to_out(appt, patients_map, profs_map)


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
async def get_appointment(
    appointment_id: uuid.UUID,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    appt = await appointment_repo.get(
        session, id=appointment_id, clinic_id=user.clinic_id  # type: ignore[arg-type]
    )
    if appt is None:
        raise NotFoundError()

    await session.refresh(appt, ["rescheduled_from"])

    patients_map, profs_map = await _enrich_appointments(session, [appt])
    if appt.rescheduled_from:
        profs_map[appt.rescheduled_from.professional_id] = profs_map.get(
            appt.rescheduled_from.professional_id, ""
        )
        rf_profs = (
            await session.execute(
                select(Professional).where(
                    Professional.id == appt.rescheduled_from.professional_id
                )
            )
        ).scalars().all()
        for p in rf_profs:
            profs_map[p.id] = p.name

    return _appt_to_out(appt, patients_map, profs_map)


@router.post("/appointments/{appointment_id}/confirm", status_code=204)
async def confirm_appointment_route(
    appointment_id: uuid.UUID,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    await confirm_appointment(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        appointment_id=appointment_id,
        actor_user_id=user.id,
    )


@router.post("/appointments/{appointment_id}/reject", status_code=204)
async def reject_appointment_route(
    appointment_id: uuid.UUID,
    body: ActionReason = ActionReason(),  # noqa: B008
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    await reject_appointment(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        appointment_id=appointment_id,
        actor_user_id=user.id,
        reason=body.reason,
    )


@router.post("/appointments/{appointment_id}/cancel", status_code=204)
async def cancel_appointment_route(
    appointment_id: uuid.UUID,
    body: ActionReason = ActionReason(),  # noqa: B008
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    await cancel_appointment(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        appointment_id=appointment_id,
        actor_user_id=user.id,
        reason=body.reason,
        is_patient=False,
    )


@router.post("/appointments/{appointment_id}/complete", status_code=204)
async def complete_appointment_route(
    appointment_id: uuid.UUID,
    body: ActionNotes = ActionNotes(),  # noqa: B008
    user: User = require_roles(*_ALL_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    await complete_appointment(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        appointment_id=appointment_id,
        actor_user_id=user.id,
        notes=body.notes,
    )


@router.post("/appointments/{appointment_id}/no-show", status_code=204)
async def no_show_appointment_route(
    appointment_id: uuid.UUID,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> None:
    await no_show_appointment(
        session,
        clinic_id=user.clinic_id,  # type: ignore[arg-type]
        appointment_id=appointment_id,
        actor_user_id=user.id,
    )


@router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentOut,
    status_code=201,
)
async def reschedule_appointment_route(
    appointment_id: uuid.UUID,
    body: AppointmentCreate,
    user: User = require_roles(*_STAFF),
    session: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]
    clinic, settings = await _get_clinic_settings(session, clinic_id)

    new_appt = await reschedule_appointment(
        session,
        clinic_id=clinic_id,
        original_id=appointment_id,
        actor_user_id=user.id,
        data=body,
        clinic_timezone=clinic.timezone,
        min_booking_notice_hours=settings.min_booking_notice_hours,
        booking_window_days=settings.booking_window_days,
    )

    await session.refresh(new_appt, ["rescheduled_from"])
    patients_map, profs_map = await _enrich_appointments(session, [new_appt])
    if new_appt.rescheduled_from:
        rf_profs = (
            await session.execute(
                select(Professional).where(
                    Professional.id == new_appt.rescheduled_from.professional_id
                )
            )
        ).scalars().all()
        for p in rf_profs:
            profs_map[p.id] = p.name
    return _appt_to_out(new_appt, patients_map, profs_map)
