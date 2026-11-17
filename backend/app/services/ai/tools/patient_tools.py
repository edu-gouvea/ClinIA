"""Ferramenta de registro de paciente."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel  # noqa: TC002

from app.services.ai.tools.base import BaseTool, ToolScope

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class RegisterPatientArgs(BaseModel):
    name: str
    birth_date: str | None = None
    email: str | None = None


class RegisterPatientTool(BaseTool):
    name = "register_patient"
    description = (
        "Cadastra ou atualiza o paciente com base no telefone da conversa. "
        "Nunca solicite o telefone — ele é obtido automaticamente."
    )
    args_schema = RegisterPatientArgs

    async def run(
        self, scope: ToolScope, args: RegisterPatientArgs, session: AsyncSession
    ) -> dict[str, Any]:
        from datetime import date

        from app.models.patient import Patient
        from app.repositories.conversation import conversation_repo
        from app.repositories.patient import patient_repo

        existing = await patient_repo.get_by_phone(session, scope.contact_phone, scope.clinic_id)

        birth_date = None
        if args.birth_date:
            with contextlib.suppress(ValueError):
                birth_date = date.fromisoformat(args.birth_date)

        if existing is None:
            patient = Patient(
                clinic_id=scope.clinic_id,
                name=args.name,
                phone=scope.contact_phone,
                birth_date=birth_date,
                email=args.email,
            )
            session.add(patient)
            await session.flush()
        else:
            patient = existing
            patient.name = args.name
            if birth_date:
                patient.birth_date = birth_date
            if args.email:
                patient.email = args.email
            await session.flush()

        scope.patient_id = patient.id
        conv = await conversation_repo.get(session, scope.conversation_id, scope.clinic_id)
        if conv and conv.patient_id is None:
            conv.patient_id = patient.id
            await session.flush()

        return {"patient_id": str(patient.id), "name": patient.name, "phone": patient.phone}
