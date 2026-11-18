"""Ponto de entrada da aplicação.

Execução local (a partir de ``backend/``)::

    uvicorn app.main:create_app --factory --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.core.errors import register_error_handlers
from app.core.logging import RequestIDMiddleware, configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    from app.services.ai.fake_agent import FakeAgent
    from app.services.channels.simulator import SimulatorChannel
    from app.services.realtime.hub import RealtimeHub

    app.state.hub = RealtimeHub()
    app.state.hub.subscribe_domain_events()
    app.state.hub.subscribe_conversation_events()
    app.state.agent = FakeAgent()
    app.state.simulator_channel = SimulatorChannel(app.state.hub)
    app.state.background_tasks: set = set()

    from app.services.channels.base import get_channel, register_channel
    register_channel(app.state.simulator_channel)

    from app.services.conversations.notifications import register_appointment_subscribers
    register_appointment_subscribers(get_session_factory(), app.state.hub, get_channel)

    yield

    for task in list(app.state.background_tasks):
        task.cancel()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        openapi_url="/api/v1/openapi.json",
        lifespan=_lifespan,
    )
    app.state.settings = settings

    # Middlewares
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Handlers de erro globais
    register_error_handlers(app)

    # Routers
    from app.api.routes import (
        auth,
        clinics,
        conversations,
        insurances,
        knowledge,
        professionals,
        simulator,
        specialties,
        users,
        ws,
    )

    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(clinics.router, prefix="/api/v1")
    app.include_router(users.router, prefix="/api/v1")
    app.include_router(specialties.router, prefix="/api/v1")
    app.include_router(insurances.router, prefix="/api/v1")
    app.include_router(professionals.router, prefix="/api/v1")
    app.include_router(knowledge.router, prefix="/api/v1")
    app.include_router(conversations.router, prefix="/api/v1")
    app.include_router(simulator.router, prefix="/api/v1")
    app.include_router(ws.router, prefix="/api/v1")

    # Rotas utilitárias
    @app.get("/api/v1/health", tags=["infra"])
    async def health() -> dict:
        factory = get_session_factory()
        async with factory() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
