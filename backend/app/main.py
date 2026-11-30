"""Ponto de entrada da aplicação.

Execução local (a partir de ``backend/``)::

    uvicorn app.main:create_app --factory --reload

A fábrica evita que a configuração seja lida no import, o que facilita os testes.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes import auth, crm, realtime, simulator, whatsapp
from app.core.config import Settings, get_settings
from app.core.database import get_db, get_session_factory
from app.core.errors import register_error_handlers
from app.core.logging import RequestIDMiddleware, configure_logging
from app.services.ai.llm import build_provider
from app.services.conversations.channel import ChannelBridge, SqlChannelMessageStore
from app.services.realtime.hub import RealtimeHub
from app.services.whatsapp.container import WhatsAppModule, build_whatsapp_module
from app.services.whatsapp.observability import configure_logging as configure_whatsapp_logging
from app.services.whatsapp.registry import GatewayRegistry

API_PREFIX = "/api/v1"


def create_app(
    settings: Settings | None = None,
    *,
    whatsapp_module: WhatsAppModule | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    configure_logging(settings.log_level)
    configure_whatsapp_logging()
    hub = RealtimeHub()
    bridge: ChannelBridge | None = None
    if whatsapp_module is None:
        # Canal ligado às conversas reais; quem injeta um módulo (testes do canal) mantém o seu handler.
        def handler_factory(registry: GatewayRegistry) -> ChannelBridge:
            nonlocal bridge
            bridge = ChannelBridge(registry, settings, hub, lambda: app.state.llm, lambda: app.state.db_scope())
            return bridge

        whatsapp_module = build_whatsapp_module(
            settings,
            handler_factory=handler_factory,
            store=SqlChannelMessageStore(lambda: app.state.db_scope()),
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await whatsapp_module.aclose()

    app = FastAPI(
        title=settings.app_name,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=f"{API_PREFIX}/redoc",
        openapi_url=f"{API_PREFIX}/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.whatsapp = whatsapp_module
    app.state.realtime = hub
    app.state.channel_bridge = bridge
    app.state.db_scope = lambda: get_session_factory()()
    app.state.llm = build_provider(settings)

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(app)

    @app.get(f"{API_PREFIX}/health", tags=["infra"])
    async def health(session: AsyncSession = Depends(get_db)) -> dict:
        await session.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(crm.router, prefix=API_PREFIX)
    app.include_router(realtime.router, prefix=API_PREFIX)
    app.include_router(whatsapp.router, prefix=API_PREFIX)
    if settings.simulator_active:
        app.include_router(simulator.router, prefix=API_PREFIX)
    return app
