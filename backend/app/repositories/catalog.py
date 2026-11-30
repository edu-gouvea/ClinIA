"""Cadastros: usuários, pacientes, profissionais, especialidades, convênios e orientações."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.models import (
    Clinic,
    Insurance,
    KnowledgeDocument,
    Patient,
    Professional,
    ProfessionalSpecialty,
    Specialty,
    User,
)

if TYPE_CHECKING:
    import uuid


async def _one(session: AsyncSession, model, clinic_id: uuid.UUID, row_id: uuid.UUID, lock: bool = False):
    query = select(model).where(model.clinic_id == clinic_id, model.id == row_id)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def _all(session: AsyncSession, model, clinic_id: uuid.UUID, order):
    return list(await session.scalars(select(model).where(model.clinic_id == clinic_id).order_by(order, model.id)))


async def get_clinic(session: AsyncSession, clinic_id: uuid.UUID, *, lock: bool = False) -> Clinic | None:
    query = select(Clinic).where(Clinic.id == clinic_id)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def get_user(session: AsyncSession, clinic_id: uuid.UUID, user_id: uuid.UUID) -> User | None:
    return await _one(session, User, clinic_id, user_id)


async def users_by_email(session: AsyncSession, email: str) -> list[User]:
    """Login: a clínica ainda não é conhecida, por isso é a única consulta sem ``clinic_id``."""
    query = select(User).where(func.lower(User.email) == email.strip().lower(), User.active)
    return list(await session.scalars(query))


async def list_users(session: AsyncSession, clinic_id: uuid.UUID) -> list[User]:
    return await _all(session, User, clinic_id, User.created_at)


async def get_patient(session: AsyncSession, clinic_id: uuid.UUID, patient_id: uuid.UUID) -> Patient | None:
    return await _one(session, Patient, clinic_id, patient_id)


async def list_patients(session: AsyncSession, clinic_id: uuid.UUID) -> list[Patient]:
    return await _all(session, Patient, clinic_id, Patient.created_at)


async def patients_by_phone(session: AsyncSession, clinic_id: uuid.UUID, phone: str) -> list[Patient]:
    query = select(Patient).where(Patient.clinic_id == clinic_id, Patient.phone == phone)
    return list(await session.scalars(query.order_by(Patient.created_at, Patient.id)))


async def get_professional(
    session: AsyncSession, clinic_id: uuid.UUID, professional_id: uuid.UUID, *, lock: bool = False
) -> Professional | None:
    return await _one(session, Professional, clinic_id, professional_id, lock)


async def list_professionals(session: AsyncSession, clinic_id: uuid.UUID) -> list[Professional]:
    return await _all(session, Professional, clinic_id, Professional.created_at)


async def list_specialties(session: AsyncSession, clinic_id: uuid.UUID) -> list[Specialty]:
    return await _all(session, Specialty, clinic_id, Specialty.created_at)


async def list_insurances(session: AsyncSession, clinic_id: uuid.UUID) -> list[Insurance]:
    return await _all(session, Insurance, clinic_id, Insurance.created_at)


async def specialty_links(
    session: AsyncSession, clinic_id: uuid.UUID, professional_id: uuid.UUID | None = None
) -> list[ProfessionalSpecialty]:
    query = select(ProfessionalSpecialty).where(ProfessionalSpecialty.clinic_id == clinic_id)
    if professional_id:
        query = query.where(ProfessionalSpecialty.professional_id == professional_id)
    return list(await session.scalars(query))


async def get_knowledge(session: AsyncSession, clinic_id: uuid.UUID, doc_id: uuid.UUID) -> KnowledgeDocument | None:
    return await _one(session, KnowledgeDocument, clinic_id, doc_id)


async def list_knowledge(session: AsyncSession, clinic_id: uuid.UUID) -> list[KnowledgeDocument]:
    return await _all(session, KnowledgeDocument, clinic_id, KnowledgeDocument.created_at)
