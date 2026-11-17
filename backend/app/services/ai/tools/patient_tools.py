"""Ferramentas de gestão de pacientes (escopo seguro)."""

from datetime import date
from typing import Any

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.patient import patient_repo
from app.services.ai.tools.base import BaseTool, ToolScope


class _RegisterPatientArgs(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    birth_date: date | None = None
    email: EmailStr | None = None


class RegisterPatientTool(BaseTool):
    name = "register_patient"
    description = (
        "Cadastra ou atualiza o paciente com base no telefone da conversa. "
        "O telefone é injetado pelo sistema — não é necessário informá-lo. "
        "Informe name, e opcionalmente birth_date (YYYY-MM-DD) e email."
    )
    args_schema = _RegisterPatientArgs

    async def run(
        self, scope: ToolScope, args: _RegisterPatientArgs, session: AsyncSession
    ) -> dict[str, Any]:
        existing = await patient_repo.get_by_phone(session, scope.contact_phone, scope.clinic_id)
        if existing is not None:
            changed = False
            if not existing.name and args.name:
                existing.name = args.name
                changed = True
            if existing.birth_date is None and args.birth_date is not None:
                existing.birth_date = args.birth_date
                changed = True
            if existing.email is None and args.email is not None:
                existing.email = str(args.email)
                changed = True
            if changed:
                await session.flush()
            scope.patient_id = existing.id
            return {"patient_id": str(existing.id), "created": False}

        patient = await patient_repo.create(
            session,
            {
                "clinic_id": scope.clinic_id,
                "name": args.name,
                "phone": scope.contact_phone,
                "birth_date": args.birth_date,
                "email": str(args.email) if args.email else None,
            },
        )

        from app.models.conversation import Conversation

        conv = await session.get(Conversation, scope.conversation_id)
        if conv is not None and conv.patient_id is None:
            conv.patient_id = patient.id
            await session.flush()

        scope.patient_id = patient.id
        return {"patient_id": str(patient.id), "created": True}
