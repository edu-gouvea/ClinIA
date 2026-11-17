"""Ferramentas de consulta à clínica, especialidades, profissionais e convênios."""

import unicodedata
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.clinic import Clinic
from app.models.insurance import Insurance
from app.models.professional import Professional, professional_specialties
from app.models.specialty import Specialty
from app.services.ai.tools.base import BaseTool, ToolScope


def _strip_accents(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ASCII", "ignore").decode().lower()


class _NoArgs(BaseModel):
    pass


class GetClinicInfoTool(BaseTool):
    name = "get_clinic_info"
    description = (
        "Retorna informações da clínica: nome, endereço, telefone, fuso horário e "
        "principais configurações (horário de funcionamento e políticas)."
    )
    args_schema = _NoArgs

    async def run(self, scope: ToolScope, args: _NoArgs, session: AsyncSession) -> dict[str, Any]:
        clinic = await session.get(Clinic, scope.clinic_id)
        if clinic is None:
            raise ValueError("Clínica não encontrada.")
        return {
            "name": clinic.name,
            "address": clinic.address,
            "phone": clinic.phone,
            "timezone": clinic.timezone,
            "settings": clinic.settings or {},
        }


class ListSpecialtiesTool(BaseTool):
    name = "list_specialties"
    description = "Lista as especialidades médicas disponíveis na clínica."
    args_schema = _NoArgs

    async def run(self, scope: ToolScope, args: _NoArgs, session: AsyncSession) -> dict[str, Any]:
        result = await session.execute(
            select(Specialty)
            .where(
                Specialty.clinic_id == scope.clinic_id,
                Specialty.is_active.is_(True),
            )
            .order_by(Specialty.name)
        )
        specialties = result.scalars().all()
        return {"specialties": [{"id": str(s.id), "name": s.name} for s in specialties]}


class _ListProfessionalsArgs(BaseModel):
    specialty_id: str | None = None


class ListProfessionalsTool(BaseTool):
    name = "list_professionals"
    description = (
        "Lista os profissionais ativos da clínica. specialty_id opcional filtra por especialidade."
    )
    args_schema = _ListProfessionalsArgs

    async def run(
        self, scope: ToolScope, args: _ListProfessionalsArgs, session: AsyncSession
    ) -> dict[str, Any]:
        import uuid as _uuid

        stmt = select(Professional).where(
            Professional.clinic_id == scope.clinic_id,
            Professional.is_active.is_(True),
        )
        if args.specialty_id:
            stmt = stmt.where(
                Professional.id.in_(
                    select(professional_specialties.c.professional_id).where(
                        professional_specialties.c.specialty_id == _uuid.UUID(args.specialty_id)
                    )
                )
            )
        result = await session.execute(stmt.order_by(Professional.name))
        professionals = result.scalars().all()
        return {
            "professionals": [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "appointment_duration_minutes": p.appointment_duration_minutes,
                    "specialties": [{"id": str(s.id), "name": s.name} for s in p.specialties],
                }
                for p in professionals
            ]
        }


class ListInsurancesTool(BaseTool):
    name = "list_insurances"
    description = "Lista os convênios aceitos pela clínica."
    args_schema = _NoArgs

    async def run(self, scope: ToolScope, args: _NoArgs, session: AsyncSession) -> dict[str, Any]:
        result = await session.execute(
            select(Insurance)
            .where(
                Insurance.clinic_id == scope.clinic_id,
                Insurance.is_active.is_(True),
            )
            .order_by(Insurance.name)
        )
        insurances = result.scalars().all()
        return {"insurances": [{"id": str(i.id), "name": i.name} for i in insurances]}


class _CheckInsuranceArgs(BaseModel):
    name: str


class CheckInsuranceTool(BaseTool):
    name = "check_insurance"
    description = (
        "Verifica se um convênio específico é aceito pela clínica. "
        "A comparação ignora acentos e maiúsculas/minúsculas."
    )
    args_schema = _CheckInsuranceArgs

    async def run(
        self, scope: ToolScope, args: _CheckInsuranceArgs, session: AsyncSession
    ) -> dict[str, Any]:
        result = await session.execute(
            select(Insurance).where(
                Insurance.clinic_id == scope.clinic_id,
                Insurance.is_active.is_(True),
            )
        )
        insurances = result.scalars().all()
        query_norm = _strip_accents(args.name)
        matches = [
            {"id": str(i.id), "name": i.name}
            for i in insurances
            if query_norm in _strip_accents(i.name) or _strip_accents(i.name) in query_norm
        ]
        return {"accepted": len(matches) > 0, "matches": matches}
