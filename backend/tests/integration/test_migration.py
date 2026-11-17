"""Teste de integração: migração Alembic sobe e desce sem erros.

Executa alembic como subprocesso para evitar conflito com o event loop do pytest-asyncio.
Restaura o schema com create_all() ao final para não afetar outros testes.

NOTA: Este teste derruba e recria todas as tabelas no banco de testes.
      Deve ser o último a rodar na suíte de integração.
"""

import asyncio
import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.database import Base

pytestmark = pytest.mark.integration

BACKEND_DIR = Path(__file__).parent.parent.parent
ALEMBIC_BIN = BACKEND_DIR / ".venv" / "bin" / "alembic"


def _run_alembic(cmd: str, database_url: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        [str(ALEMBIC_BIN)] + cmd.split(),
        capture_output=True,
        text=True,
        cwd=str(BACKEND_DIR),
        env=env,
    )
    assert result.returncode == 0, (
        f"`alembic {cmd}` falhou com código {result.returncode}:\n"
        f"STDOUT: {result.stdout}\n"
        f"STDERR: {result.stderr}"
    )


def test_migration_roundtrip(test_settings):
    """Verifica que a migração 0001 pode ser aplicada e revertida."""
    db_url = test_settings.test_database_url

    # Parte do zero — derruba tudo se já existir
    _run_alembic("downgrade base", db_url)

    # Aplica a migração inicial
    _run_alembic("upgrade head", db_url)

    # Reverte a migração
    _run_alembic("downgrade base", db_url)

    # Restaura o schema via create_all para os demais testes da sessão
    async def _restore():
        engine = create_async_engine(db_url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(_restore())
