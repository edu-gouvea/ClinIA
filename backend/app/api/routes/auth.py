"""Login, renovação e identidade."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_context, get_db
from app.core.config import Settings
from app.schemas.api import LoginIn, RefreshIn
from app.services import auth as auth_service
from app.services.context import ClinicContext

router = APIRouter(prefix="/auth", tags=["auth"])


def _user(user) -> dict:
    return {"id": str(user.id), "name": user.name, "email": user.email, "role": user.job_title, "access": user.role}


def _tokens(tokens: auth_service.Tokens) -> dict:
    return {"accessToken": tokens.access, "refreshToken": tokens.refresh, "user": _user(tokens.user)}


@router.post("/login")
async def login(
    body: LoginIn, session: AsyncSession = Depends(get_db), settings: Settings = Depends(get_app_settings)
) -> dict:
    tokens = await auth_service.login(session, settings, body.email, body.password, body.clinic)
    await session.commit()
    return _tokens(tokens)


@router.post("/refresh")
async def refresh(
    body: RefreshIn, session: AsyncSession = Depends(get_db), settings: Settings = Depends(get_app_settings)
) -> dict:
    return _tokens(await auth_service.refresh(session, settings, body.refresh_token))


@router.get("/me")
async def me(ctx: ClinicContext = Depends(get_context)) -> dict:
    return _user(ctx.actor)
