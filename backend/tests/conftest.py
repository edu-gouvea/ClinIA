"""Fixtures de teste: ambiente isolado, banco isolado por transação e AsyncClient."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator  # noqa: TC003
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from app.core.config import Settings
from app.core.database import get_db, leave_clinic
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Garante que variáveis do ambiente do desenvolvedor não vazem para os testes."""
    for name in list(os.environ):
        if name.startswith(("WHATSAPP_", "SIMULATOR_")):
            monkeypatch.delenv(name, raising=False)

# ── motor de teste (compartilhado pela sessão inteira) ────────────────────────

@pytest.fixture(scope="session")
def test_settings() -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/clinia_test",
        test_database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/clinia_test",
        jwt_secret="test-secret",
        log_level="WARNING",
        _env_file=None,  # type: ignore[call-arg]
    )


@pytest.fixture(scope="session")
def event_loop_policy():
    return asyncio.DefaultEventLoopPolicy()


def _alembic_config(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["url"] = url
    return config


@pytest_asyncio.fixture(scope="session")
async def db_engine(test_settings: Settings):
    """Aplica as migrações reais uma vez por sessão (RLS, exclusões e triggers inclusos)."""
    url = test_settings.test_database_url
    engine = create_async_engine(url, echo=False)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS clinia CASCADE"))
        await conn.execute(text("DROP TABLE IF EXISTS public.alembic_version"))
    await asyncio.to_thread(command.upgrade, _alembic_config(url), "head")
    yield engine
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS clinia CASCADE"))
        await conn.execute(text("DROP TABLE IF EXISTS public.alembic_version"))
    await engine.dispose()


# ── isolamento por transação ──────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    async with db_engine.connect() as conn:
        await conn.begin()
        session_factory = async_sessionmaker(
            conn, expire_on_commit=False, autoflush=False, join_transaction_mode="create_savepoint"
        )
        async with session_factory() as session:
            yield session
            await session.rollback()


# ── AsyncClient com get_db sobrescrito ────────────────────────────────────────

@pytest_asyncio.fixture
async def client(  # noqa: E501
    test_settings: Settings, db_session: AsyncSession
) -> AsyncGenerator[AsyncClient, None]:
    app = create_app(test_settings)

    async def override_get_db():
        # Cada requisição começa como uma conexão nova do pool: papel do proprietário, sem clínica.
        await leave_clinic(db_session)
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    @asynccontextmanager
    async def db_scope():
        # O canal (webhook, simulador, envio) usa a mesma transação revertida do teste.
        yield db_session

    app.state.db_scope = db_scope

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
