"""Dependências FastAPI compartilhadas entre rotas."""

from collections.abc import AsyncGenerator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import enter_clinic
from app.core.database import get_db as _get_db
from app.core.errors import UnauthorizedError
from app.core.security import TokenClaims, decode_token
from app.repositories import catalog as catalog_repo
from app.services.ai.agents import Limits
from app.services.ai.llm import LLMProvider
from app.services.context import ClinicContext
from app.services.conversations.channel import ChannelBridge
from app.services.realtime.hub import RealtimeHub
from app.services.whatsapp.container import WhatsAppModule
from app.services.whatsapp.outbound import PatientMessenger

# Re-exporta get_db para que as rotas importem apenas de api.deps
get_db = _get_db


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


# --- WhatsApp / Integrações ---
def get_whatsapp_module(request: Request) -> WhatsAppModule:
    return request.app.state.whatsapp


def get_patient_messenger(request: Request) -> PatientMessenger:
    """Use na rota de resposta do atendente: ``Depends(get_patient_messenger)``."""
    return request.app.state.whatsapp.messenger


# --- Autenticação e contexto da clínica ---
def get_hub(request: Request) -> RealtimeHub:
    return request.app.state.realtime


def get_channel_bridge(request: Request) -> ChannelBridge | None:
    return request.app.state.channel_bridge


def get_llm(request: Request) -> LLMProvider:
    return request.app.state.llm


def get_agent_limits(settings: Settings = Depends(get_app_settings)) -> Limits:
    return Limits(max_steps=settings.agent_max_steps, history_messages=settings.agent_history_messages)


def get_claims(request: Request, settings: Settings = Depends(get_app_settings)) -> TokenClaims:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError()
    return decode_token(settings, token, "access")


async def get_context(
    claims: TokenClaims = Depends(get_claims),
    session: AsyncSession = Depends(get_db),
    hub: RealtimeHub = Depends(get_hub),
) -> AsyncGenerator[ClinicContext, None]:
    """Uma transação por requisição, restrita à clínica do usuário (RLS).

    Confirma ao final, publica os tópicos alterados no tempo real e roda os efeitos pós-commit.
    """
    await enter_clinic(session, claims.clinic_id)
    clinic = await catalog_repo.get_clinic(session, claims.clinic_id)
    user = await catalog_repo.get_user(session, claims.clinic_id, claims.user_id)
    if not clinic or not user or not user.active:
        raise UnauthorizedError("Sessão inválida ou expirada. Entre novamente.")
    ctx = ClinicContext(session=session, clinic=clinic, actor=user)
    try:
        yield ctx
    except BaseException:
        await session.rollback()
        raise
    await session.commit()
    hub.publish(clinic.id, ctx.changed)
    for effect in ctx.after_commit:
        await effect()
