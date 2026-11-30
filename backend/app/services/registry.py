"""Cadastros: pacientes, profissionais, clínica e base de conhecimento.

Mesmas regras de ``src/lib/services.ts`` (patient.save, professional.save, clinic.save, knowledge.save).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import time

from sqlalchemy import delete

from app.core.errors import ConflictError, NotFoundError, ValidationError, field_error
from app.models import (
    ClinicHour,
    Insurance,
    KnowledgeDocument,
    Patient,
    Professional,
    ProfessionalAvailability,
    ProfessionalSpecialty,
    Specialty,
)
from app.repositories import catalog as catalog_repo
from app.services.context import ClinicContext, national_phone, parse_time

WeekSlot = tuple[int, str, str]  # (dia 0–6, "HH:MM", "HH:MM")


@dataclass
class PatientInput:
    name: str
    phone: str
    insurance: str = ""
    notes: str = ""
    allow_shared_phone: bool = False


@dataclass
class ProfessionalInput:
    name: str
    specialties: list[str]
    active: bool = True
    color: str = "#2563eb"
    availability: list[WeekSlot] = field(default_factory=list)


@dataclass
class ClinicInput:
    name: str
    address: str
    phone: str
    timezone: str
    insurance: list[str]
    specialties: list[str]
    hours: list[WeekSlot]


def _time(value: str) -> time:
    return time(int(value[:2]), int(value[3:5]))


def validate_hours(slots: list[WeekSlot], field_name: str = "availability") -> None:
    for day, start, end in slots:
        if not 0 <= day <= 6:
            raise ValidationError("Dia da semana inválido.", field_name)
        if parse_time(start) >= parse_time(end):
            raise ValidationError("O início da disponibilidade deve ser anterior ao fim.", field_name)
    for index, (day, start, end) in enumerate(slots):
        if any(day == d and start < e and end > s for d, s, e in slots[index + 1 :]):
            raise ValidationError("Há faixas de disponibilidade sobrepostas no mesmo dia.", field_name)


# ── pacientes ────────────────────────────────────────────────────────────────


async def save_patient(ctx: ClinicContext, data: PatientInput, patient_id: uuid.UUID | None = None) -> Patient:
    name = data.name.strip()
    if len(name) < 2:
        raise ValidationError("Informe o nome do paciente.", "name")
    phone = national_phone(data.phone)
    if len(phone) not in (10, 11):
        raise ValidationError("Informe um telefone com DDD e 10 ou 11 dígitos.", "phone")
    duplicate = next(
        (p for p in await catalog_repo.patients_by_phone(ctx.session, ctx.clinic_id, phone) if p.id != patient_id), None
    )
    if duplicate and not data.allow_shared_phone:
        raise field_error(
            ConflictError,
            f"Este telefone já está vinculado a {duplicate.name}. "
            "Confira o cadastro ou confirme que o contato é compartilhado.",
            "phone",
        )
    if patient_id:
        patient = await catalog_repo.get_patient(ctx.session, ctx.clinic_id, patient_id)
        if not patient:
            raise NotFoundError("Paciente não encontrado.")
    else:
        patient = Patient(clinic_id=ctx.clinic_id, id=uuid.uuid4(), created_at=ctx.now)
        ctx.session.add(patient)
    patient.name, patient.phone = name, phone
    patient.insurance, patient.administrative_notes = data.insurance.strip(), data.notes.strip()
    patient.registration_pending = False
    ctx.audit("patient.save", "patient", patient.id, "Cadastro de paciente salvo.")
    await ctx.session.flush()
    return patient


# ── profissionais ────────────────────────────────────────────────────────────


async def save_professional(
    ctx: ClinicContext, data: ProfessionalInput, professional_id: uuid.UUID | None = None
) -> Professional:
    ctx.require("team.manage")
    name = data.name.strip()
    if len(name) < 2:
        raise ValidationError("Informe o nome do profissional.", "name")
    catalog = {s.name: s.id for s in await catalog_repo.list_specialties(ctx.session, ctx.clinic_id) if s.active}
    wanted = list(dict.fromkeys(data.specialties))
    if not wanted or any(item not in catalog for item in wanted):
        raise ValidationError("Selecione pelo menos uma especialidade cadastrada na clínica.", "specialties")
    validate_hours(data.availability)

    if professional_id:
        professional = await catalog_repo.get_professional(ctx.session, ctx.clinic_id, professional_id, lock=True)
        if not professional:
            raise NotFoundError("Profissional não encontrado.")
    else:
        professional = Professional(clinic_id=ctx.clinic_id, id=uuid.uuid4(), created_at=ctx.now)
        ctx.session.add(professional)
    professional.name, professional.active, professional.color = name, data.active, data.color
    await ctx.session.flush()

    # Vínculos com consultas são preservados: o que saiu da lista é apenas inativado.
    wanted_ids = {catalog[item] for item in wanted}
    links = {
        link.specialty_id: link
        for link in await catalog_repo.specialty_links(ctx.session, ctx.clinic_id, professional.id)
    }
    for specialty_id, link in links.items():
        link.active = specialty_id in wanted_ids
    for specialty_id in wanted_ids - links.keys():
        ctx.session.add(
            ProfessionalSpecialty(clinic_id=ctx.clinic_id, professional_id=professional.id, specialty_id=specialty_id)
        )
    await ctx.session.execute(
        delete(ProfessionalAvailability).where(
            ProfessionalAvailability.clinic_id == ctx.clinic_id,
            ProfessionalAvailability.professional_id == professional.id,
        )
    )
    for day, start, end in data.availability:
        ctx.session.add(
            ProfessionalAvailability(
                clinic_id=ctx.clinic_id,
                professional_id=professional.id,
                weekday=day,
                starts_at=_time(start),
                ends_at=_time(end),
            )
        )
    ctx.audit("professional.save", "professional", professional.id, "Cadastro de profissional salvo.")
    await ctx.session.flush()
    return professional


# ── clínica ──────────────────────────────────────────────────────────────────


async def _sync_names(ctx: ClinicContext, model, existing: list, names: list[str]) -> None:
    by_name = {row.name: row for row in existing}
    for row in existing:
        row.active = row.name in names
    for name in names:
        if name not in by_name:
            ctx.session.add(model(clinic_id=ctx.clinic_id, name=name))


async def save_clinic(ctx: ClinicContext, data: ClinicInput) -> None:
    ctx.require("clinic.manage")
    clinic = await catalog_repo.get_clinic(ctx.session, ctx.clinic_id, lock=True)
    if not data.name.strip() or not data.address.strip():
        raise ValidationError("Informe nome e endereço da clínica.", "address")
    phone = national_phone(data.phone)
    if len(phone) not in (10, 11):
        raise ValidationError("Informe um telefone com DDD e 10 ou 11 dígitos para a clínica.", "phone")
    # Toda data guardada é hora de parede deste fuso: mudá-lo moveria a agenda inteira.
    if data.timezone != clinic.timezone:
        raise ValidationError("O fuso da clínica é definido na implantação e não pode ser alterado aqui.", "timezone")
    specialties = list(dict.fromkeys(item.strip() for item in data.specialties))
    if not specialties or any(not item for item in specialties):
        raise ValidationError("Cadastre pelo menos uma especialidade com nome válido.", "specialties")
    insurances = list(dict.fromkeys(item.strip() for item in data.insurance if item.strip()))

    current = await catalog_repo.list_specialties(ctx.session, ctx.clinic_id)
    names = {row.id: row.name for row in current}
    active_people = {p.id for p in await catalog_repo.list_professionals(ctx.session, ctx.clinic_id) if p.active}
    for link in await catalog_repo.specialty_links(ctx.session, ctx.clinic_id):
        if link.active and link.professional_id in active_people and names[link.specialty_id] not in specialties:
            raise field_error(
                ConflictError,
                f"A especialidade {names[link.specialty_id]} está vinculada a um profissional ativo "
                "e deve ser mantida.",
                "specialties",
            )
    validate_hours(data.hours, "hours")

    clinic.name, clinic.address, clinic.phone = data.name.strip(), data.address.strip(), phone
    await _sync_names(ctx, Specialty, current, specialties)
    await _sync_names(ctx, Insurance, await catalog_repo.list_insurances(ctx.session, ctx.clinic_id), insurances)
    await ctx.session.execute(delete(ClinicHour).where(ClinicHour.clinic_id == ctx.clinic_id))
    for day, start, end in data.hours:
        ctx.session.add(ClinicHour(clinic_id=ctx.clinic_id, weekday=day, starts_at=_time(start), ends_at=_time(end)))
    ctx.audit("clinic.save", "clinic", clinic.id, "Dados da clínica atualizados.")
    await ctx.session.flush()


# ── base de conhecimento ─────────────────────────────────────────────────────


async def save_knowledge(
    ctx: ClinicContext, title: str, category: str, content: str, archived: bool, doc_id: uuid.UUID | None = None
) -> KnowledgeDocument:
    ctx.require("clinic.manage")
    title, category, content = title.strip(), category.strip(), content.strip()
    if not (title and category and content):
        raise ValidationError("Preencha título, categoria e conteúdo da orientação.", "content")
    if doc_id:
        document = await catalog_repo.get_knowledge(ctx.session, ctx.clinic_id, doc_id)
        if not document:
            raise NotFoundError("Orientação não encontrada.")
    else:
        document = KnowledgeDocument(clinic_id=ctx.clinic_id, id=uuid.uuid4(), created_at=ctx.now)
        ctx.session.add(document)
    document.title, document.category, document.content, document.archived = title, category, content, archived
    ctx.audit("knowledge.save", "knowledge", document.id, "Orientação salva.")
    await ctx.session.flush()
    return document
