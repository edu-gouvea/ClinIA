"""Rotas de disponibilidade e horários."""

import uuid
from datetime import UTC, date, datetime, timedelta
from itertools import combinations
from time import strptime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.core.errors import BusinessRuleError, ConflictError, ForbiddenError, NotFoundError
from app.models.clinic import Clinic
from app.models.professional import Professional, professional_specialties
from app.models.user import User, UserRole
from app.repositories.availability import availability_block_repo, availability_rule_repo
from app.schemas.availability import (
    BlockCreate,
    BlockOut,
    RulesBody,
    RulesListOut,
    SlotOut,
    SlotsResponse,
)
from app.schemas.clinic import ClinicSettingsSchema
from app.services import audit
from app.services.scheduling.service import get_slots_for_professional

router = APIRouter(tags=["availability"])

_UTC = UTC

_ALL_ROLES = (UserRole.ADMIN, UserRole.ATTENDANT, UserRole.PROFESSIONAL)
_ADMIN_ONLY = (UserRole.ADMIN,)
_ADMIN_ATTENDANT = (UserRole.ADMIN, UserRole.ATTENDANT)


def _parse_time_str(s: str):
    """Converte 'HH:MM' para datetime.time, levanta ValueError se inválido."""
    from datetime import time as _time

    try:
        parsed = strptime(s, "%H:%M")
        return _time(parsed.tm_hour, parsed.tm_min)
    except ValueError as e:
        raise BusinessRuleError(f"Horário inválido: {s!r}. Use formato HH:MM.") from e


async def _get_linked_professional(
    session: AsyncSession, user: User
) -> Professional | None:
    """Retorna o Professional vinculado ao user, se existir."""
    result = await session.execute(
        select(Professional).where(
            Professional.user_id == user.id,
            Professional.clinic_id == user.clinic_id,
        )
    )
    return result.scalar_one_or_none()


async def _get_professional_or_404(
    session: AsyncSession, professional_id: uuid.UUID, clinic_id: uuid.UUID
) -> Professional:
    result = await session.execute(
        select(Professional).where(
            Professional.id == professional_id,
            Professional.clinic_id == clinic_id,
        )
    )
    prof = result.scalar_one_or_none()
    if prof is None:
        raise NotFoundError("Profissional não encontrado na clínica.")
    return prof


async def _get_clinic(session: AsyncSession, clinic_id: uuid.UUID) -> Clinic:
    clinic = await session.get(Clinic, clinic_id)
    if clinic is None:
        raise NotFoundError("Clínica não encontrada.")
    return clinic


def _format_time_with_offset(dt: datetime, tz: ZoneInfo) -> str:
    local = dt.astimezone(tz)
    offset = local.strftime("%z")  # e.g. "-0300"
    offset_str = f"{offset[:-2]}:{offset[-2:]}"  # "-03:00"
    return f"{local.strftime('%H:%M')}{offset_str}"


# ---------------------------------------------------------------------------
# GET /professionals/{id}/availability-rules
# ---------------------------------------------------------------------------


@router.get(
    "/professionals/{professional_id}/availability-rules",
    response_model=RulesListOut,
)
async def get_availability_rules(
    professional_id: uuid.UUID,
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> RulesListOut:
    prof = await _get_professional_or_404(session, professional_id, user.clinic_id)  # type: ignore[arg-type]

    if user.role == UserRole.PROFESSIONAL:
        linked = await _get_linked_professional(session, user)
        if linked is None or linked.id != prof.id:
            raise ForbiddenError("Profissional só pode ver suas próprias regras.")

    rules = await availability_rule_repo.list_for_professional(
        session, professional_id, user.clinic_id  # type: ignore[arg-type]
    )
    from app.schemas.availability import AvailabilityRuleOut

    return RulesListOut(items=[AvailabilityRuleOut.model_validate(r) for r in rules])


# ---------------------------------------------------------------------------
# PUT /professionals/{id}/availability-rules
# ---------------------------------------------------------------------------


@router.put(
    "/professionals/{professional_id}/availability-rules",
    response_model=RulesListOut,
)
async def replace_availability_rules(
    professional_id: uuid.UUID,
    body: RulesBody,
    user: User = require_roles(*_ADMIN_ONLY),
    session: AsyncSession = Depends(get_db),
) -> RulesListOut:
    await _get_professional_or_404(session, professional_id, user.clinic_id)  # type: ignore[arg-type]

    # Validate each rule and check for overlaps per weekday
    by_day: dict[int, list[tuple]] = {}
    for r in body.rules:
        st = _parse_time_str(r.start_time)
        et = _parse_time_str(r.end_time)
        if st >= et:
            raise BusinessRuleError(
                f"weekday {r.weekday}: start_time deve ser antes de end_time."
            )
        by_day.setdefault(r.weekday, []).append((st, et))

    for wd, intervals in by_day.items():
        for (s1, e1), (s2, e2) in combinations(intervals, 2):
            if s1 < e2 and s2 < e1:
                raise BusinessRuleError(f"weekday {wd}: regras se sobrepõem.")

    rules_dicts = [
        {
            "weekday": r.weekday,
            "start_time": _parse_time_str(r.start_time),
            "end_time": _parse_time_str(r.end_time),
        }
        for r in body.rules
    ]

    new_rules = await availability_rule_repo.replace_for_professional(
        session,
        professional_id,
        user.clinic_id,  # type: ignore[arg-type]
        rules_dicts,
    )

    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="availability_rule.replaced",
        entity_type="professional",
        entity_id=professional_id,
        data={"rules_count": len(new_rules)},
    )

    from app.schemas.availability import AvailabilityRuleOut

    return RulesListOut(items=[AvailabilityRuleOut.model_validate(r) for r in new_rules])


# ---------------------------------------------------------------------------
# GET /availability-blocks
# ---------------------------------------------------------------------------


@router.get("/availability-blocks", response_model=list[BlockOut])
async def list_availability_blocks(
    professional_id: uuid.UUID | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> list[BlockOut]:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]

    date_from_dt = (
        datetime(date_from.year, date_from.month, date_from.day, tzinfo=_UTC)
        if date_from
        else None
    )
    date_to_dt = (
        datetime(date_to.year, date_to.month, date_to.day, 23, 59, 59, tzinfo=_UTC)
        if date_to
        else None
    )

    if user.role == UserRole.PROFESSIONAL:
        linked = await _get_linked_professional(session, user)
        if linked is None:
            return []
        effective_prof_id = linked.id
    else:
        effective_prof_id = professional_id  # type: ignore[assignment]

    blocks = await availability_block_repo.list_for_clinic_period(
        session,
        clinic_id,
        professional_id=effective_prof_id,
        date_from_dt=date_from_dt,
        date_to_dt=date_to_dt,
    )
    return [BlockOut.model_validate(b) for b in blocks]


# ---------------------------------------------------------------------------
# POST /availability-blocks
# ---------------------------------------------------------------------------


@router.post("/availability-blocks", response_model=BlockOut, status_code=201)
async def create_availability_block(
    body: BlockCreate,
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> BlockOut:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]
    clinic = await _get_clinic(session, clinic_id)
    tz = ZoneInfo(clinic.timezone)

    # Determine effective professional_id based on role
    if user.role == UserRole.PROFESSIONAL:
        linked = await _get_linked_professional(session, user)
        if linked is None:
            raise ForbiddenError("Usuário não vinculado a nenhum profissional.")
        effective_prof_id: uuid.UUID | None = linked.id
        if body.professional_id is not None and body.professional_id != linked.id:
            raise ForbiddenError("Profissional só pode criar bloqueios para si mesmo.")
    elif user.role == UserRole.ATTENDANT:
        if body.professional_id is None:
            raise ForbiddenError(
                "Atendente não pode criar bloqueios de clínica inteira. "
                "Informe professional_id."
            )
        effective_prof_id = body.professional_id
    else:  # ADMIN
        effective_prof_id = body.professional_id

    # Validate professional belongs to clinic if provided
    if effective_prof_id is not None:
        await _get_professional_or_404(session, effective_prof_id, clinic_id)

    # Convert to UTC datetimes
    if body.all_day and body.date is not None:
        end_date = body.date_end if body.date_end else body.date
        if body.date_end is not None and body.date_end < body.date:
            raise BusinessRuleError("date_end deve ser igual ou posterior a date.")
        starts_at_local = datetime(
            body.date.year, body.date.month, body.date.day, 0, 0, 0, tzinfo=tz
        )
        ends_at_local = datetime(
            end_date.year, end_date.month, end_date.day, 0, 0, 0, tzinfo=tz
        ) + timedelta(days=1)
        starts_at_utc = starts_at_local.astimezone(_UTC)
        ends_at_utc = ends_at_local.astimezone(_UTC)
    elif body.starts_at is not None and body.ends_at is not None:
        starts_at_utc = body.starts_at
        ends_at_utc = body.ends_at
        if ends_at_utc <= starts_at_utc:
            raise BusinessRuleError("ends_at deve ser posterior a starts_at.")
    else:
        raise BusinessRuleError(
            "Informe (starts_at e ends_at) ou (date e all_day=true)."
        )

    # Check for conflicting appointments
    conflicting = await availability_block_repo.find_overlapping_appointments(
        session, clinic_id, effective_prof_id, starts_at_utc, ends_at_utc
    )
    if conflicting:
        raise ConflictError(
            "Bloco cobre agendamentos pendentes ou confirmados.",
            details={
                "appointments": [
                    {
                        "id": str(a.id),
                        "startsAt": a.starts_at.isoformat(),
                        "status": a.status,
                    }
                    for a in conflicting
                ]
            },
        )

    from app.models.availability import AvailabilityBlock

    block = AvailabilityBlock(
        clinic_id=clinic_id,
        professional_id=effective_prof_id,
        starts_at=starts_at_utc,
        ends_at=ends_at_utc,
        reason=body.reason,
        created_by_user_id=user.id,
    )
    session.add(block)
    await session.flush()

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="availability_block.created",
        entity_type="availability_block",
        entity_id=block.id,
        data={
            "professional_id": str(effective_prof_id) if effective_prof_id else None,
            "starts_at": starts_at_utc.isoformat(),
            "ends_at": ends_at_utc.isoformat(),
        },
    )
    return BlockOut.model_validate(block)


# ---------------------------------------------------------------------------
# DELETE /availability-blocks/{id}
# ---------------------------------------------------------------------------


@router.delete("/availability-blocks/{block_id}", status_code=204)
async def delete_availability_block(
    block_id: uuid.UUID,
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> None:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]

    block = await availability_block_repo.get(session, id=block_id, clinic_id=clinic_id)
    if block is None:
        raise NotFoundError("Bloco não encontrado.")

    if user.role == UserRole.PROFESSIONAL:
        linked = await _get_linked_professional(session, user)
        if linked is None or block.professional_id != linked.id:
            raise ForbiddenError(
                "Profissional só pode remover seus próprios bloqueios."
            )

    await audit.record(
        session,
        clinic_id=clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="availability_block.deleted",
        entity_type="availability_block",
        entity_id=block_id,
        data={
            "professional_id": str(block.professional_id) if block.professional_id else None
        },
    )
    await session.delete(block)
    await session.flush()


# ---------------------------------------------------------------------------
# GET /slots
# ---------------------------------------------------------------------------


@router.get("/slots", response_model=SlotsResponse)
async def get_slots(
    professional_id: uuid.UUID | None = Query(None),
    specialty_id: uuid.UUID | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    limit: int | None = Query(None, ge=1),
    user: User = require_roles(*_ALL_ROLES),
    session: AsyncSession = Depends(get_db),
) -> SlotsResponse:
    clinic_id: uuid.UUID = user.clinic_id  # type: ignore[assignment]

    if professional_id is None and specialty_id is None:
        raise BusinessRuleError(
            "Informe professional_id ou specialty_id para listar horários."
        )

    today = datetime.now(UTC).date()
    if date_from is None:
        date_from = today
    if date_to is None:
        date_to = today + timedelta(days=6)

    if (date_to - date_from).days > 31:
        raise BusinessRuleError("O período máximo para busca de horários é 31 dias.")

    clinic = await _get_clinic(session, clinic_id)
    settings = ClinicSettingsSchema.model_validate(clinic.settings)
    tz = ZoneInfo(clinic.timezone)

    # Gather list of professionals to query
    if professional_id is not None:
        prof = await _get_professional_or_404(session, professional_id, clinic_id)
        professionals = [prof]
    else:
        stmt = select(Professional).where(
            Professional.clinic_id == clinic_id,
            Professional.is_active.is_(True),
            Professional.id.in_(
                select(professional_specialties.c.professional_id).where(
                    professional_specialties.c.specialty_id == specialty_id
                )
            ),
        )
        result = await session.execute(stmt)
        professionals = list(result.scalars().all())

    all_slots: list[SlotOut] = []
    now = datetime.now(UTC)

    for prof in professionals:
        slots = await get_slots_for_professional(
            session=session,
            clinic_id=clinic_id,
            professional_id=prof.id,
            duration_minutes=prof.appointment_duration_minutes,
            timezone=clinic.timezone,
            date_from=date_from,
            date_to=date_to,
            min_booking_notice_hours=settings.min_booking_notice_hours,
            booking_window_days=settings.booking_window_days,
            now=now,
        )
        for slot in slots:
            local_start = slot.starts_at.astimezone(tz)
            all_slots.append(
                SlotOut(
                    professional_id=prof.id,
                    professional_name=prof.name,
                    date=local_start.date().isoformat(),
                    start=_format_time_with_offset(slot.starts_at, tz),
                    end=_format_time_with_offset(slot.ends_at, tz),
                )
            )

    all_slots.sort(key=lambda s: (s.date, s.start, str(s.professional_id)))

    if limit is not None:
        all_slots = all_slots[:limit]

    return SlotsResponse(slots=all_slots)
