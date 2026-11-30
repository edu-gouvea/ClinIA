"""Engine assíncrono, sessionmaker e dependência FastAPI para o banco de dados."""

import uuid
from collections.abc import AsyncGenerator
from datetime import datetime

from sqlalchemy import DateTime, MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

SCHEMA = "clinia"
APP_ROLE = "clinia_app"

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: DateTime(timezone=True)}


def _make_engine(url: str):
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        echo=False,
    )


def _make_session_factory(url: str) -> async_sessionmaker[AsyncSession]:
    engine = _make_engine(url)
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = _make_session_factory(get_settings().database_url)
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def enter_clinic(session: AsyncSession, clinic_id: uuid.UUID | str) -> None:
    """Restringe a transação atual a uma clínica (RLS).

    Assume o papel sem privilégios ``clinia_app`` e define ``clinia.clinic_id``; ambos valem
    só até o fim da transação, então não vazam pelo pool. Deve ser chamado no início de toda
    transação que toca dados de clínica. Sem isso a conexão é a do proprietário, usada apenas
    onde a clínica ainda não é conhecida (login, roteamento de webhook, seed).
    """
    await session.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
    await session.execute(
        text("SELECT set_config('clinia.clinic_id', :clinic_id, true)"), {"clinic_id": str(clinic_id)}
    )


async def leave_clinic(session: AsyncSession) -> None:
    """Volta ao papel do proprietário na transação atual (uso em testes e no seed)."""
    await session.execute(text("RESET ROLE"))
    await session.execute(text("SELECT set_config('clinia.clinic_id', '', true)"))
