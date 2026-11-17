"""Ferramentas de informação da clínica."""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


def _strip_accents(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ASCII", "ignore").decode().lower()


class _NoArgs(BaseModel):
    pass


class GetClinicInfoTool(BaseTool):
    name = "get_clinic_info"
    description = "Retorna informações gerais da clínica (nome, endereço, telefone, horários)."
    args_schema = _NoArgs

    async def run(
        self, scope: ToolScope, args: _NoArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.models.clinic import Clinic

        clinic = await session.get(Clinic, scope.clinic_id)
        if clinic is None:
            return {"name": "Clínica"}
        return {
            "name": clinic.name,
            "address": clinic.address,
            "phone": clinic.phone,
            "timezone": clinic.timezone,
        }


class ListSpecialtiesTool(BaseTool):
    name = "list_specialties"
    description = "Lista as especialidades disponíveis na clínica."
    args_schema = _NoArgs

    async def run(
        self, scope: ToolScope, args: _NoArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.repositories.specialty import specialty_repo

        specialties, _ = await specialty_repo.list_by_name(session, scope.clinic_id, page_size=50)
        return {"specialties": [{"id": str(s.id), "name": s.name} for s in specialties]}


class _ListProfsArgs(BaseModel):
    specialty_name: str | None = None


class ListProfessionalsTool(BaseTool):
    name = "list_professionals"
    description = "Lista os profissionais disponíveis. Pode filtrar por especialidade."
    args_schema = _ListProfsArgs

    async def run(
        self, scope: ToolScope, args: _ListProfsArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.repositories.professional import professional_repo
        from app.repositories.specialty import specialty_repo

        specialty_id = None
        if args.specialty_name:
            spec = await specialty_repo.get_by_name(session, scope.clinic_id, args.specialty_name)
            if spec is None:
                needle = _strip_accents(args.specialty_name)
                specs, _ = await specialty_repo.list_by_name(
                    session, scope.clinic_id, page_size=50
                )
                match = next((s for s in specs if _strip_accents(s.name) == needle), None)
                if match:
                    specialty_id = match.id
            else:
                specialty_id = spec.id

        profs, _ = await professional_repo.list_with_filters(
            session, scope.clinic_id, specialty_id=specialty_id, page_size=50
        )
        return {
            "professionals": [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "specialties": [s.name for s in p.specialties],
                    "duration_minutes": p.appointment_duration_minutes,
                }
                for p in profs
            ]
        }


class ListInsurancesTool(BaseTool):
    name = "list_insurances"
    description = "Lista os convênios aceitos pela clínica."
    args_schema = _NoArgs

    async def run(
        self, scope: ToolScope, args: _NoArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.repositories.insurance import insurance_repo

        ins, _ = await insurance_repo.list_by_name(session, scope.clinic_id, page_size=50)
        return {"insurances": [{"id": str(i.id), "name": i.name} for i in ins]}


class _CheckInsArgs(BaseModel):
    insurance_name: str


class CheckInsuranceTool(BaseTool):
    name = "check_insurance"
    description = "Verifica se um convênio específico é aceito pela clínica."
    args_schema = _CheckInsArgs

    async def run(
        self, scope: ToolScope, args: _CheckInsArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from app.repositories.insurance import insurance_repo

        needle = _strip_accents(args.insurance_name)
        ins, _ = await insurance_repo.list_by_name(session, scope.clinic_id, page_size=50)
        match = next((i for i in ins if _strip_accents(i.name) == needle), None)
        if match:
            return {"accepted": True, "insurance": {"id": str(match.id), "name": match.name}}
        return {"accepted": False}
