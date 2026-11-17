"""Rotas de autenticação: login, refresh e /me."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import Settings, get_settings
from app.models.user import User
from app.schemas.auth import LoginRequest, MeResponse, RefreshRequest, TokenResponse, TokenUser
from app.services import audit
from app.services import auth as auth_service

router = APIRouter(tags=["auth"])


def _build_response(
    user: User, access_token: str, refresh_token: str, settings: Settings
) -> TokenResponse:
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.jwt_access_minutes * 60,
        user=TokenUser.model_validate(user),
    )


@router.post("/auth/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    user, access_token, refresh_token = await auth_service.login(
        session, body.email, body.password, settings
    )
    await audit.record(
        session,
        clinic_id=user.clinic_id,
        actor_type="user",
        actor_user_id=user.id,
        action="login.ok",
        entity_type="user",
        entity_id=user.id,
        data={"email": user.email},
    )
    return _build_response(user, access_token, refresh_token, settings)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh(
    body: RefreshRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    user, access_token, refresh_token = await auth_service.refresh(
        session, body.refresh_token, settings
    )
    return _build_response(user, access_token, refresh_token, settings)


@router.get("/auth/me", response_model=MeResponse)
async def me(user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse.model_validate(user)
