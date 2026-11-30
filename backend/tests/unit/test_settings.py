"""Configuração: URLs de banco dos provedores gerenciados e segredos exigidos em produção."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql://u:p@db.example:5432/postgres", "postgresql+asyncpg://u:p@db.example:5432/postgres"),
        ("postgres://u:p@db.example:5432/postgres", "postgresql+asyncpg://u:p@db.example:5432/postgres"),
        (
            "postgresql://u:p@db.example:5432/postgres?sslmode=require",
            "postgresql+asyncpg://u:p@db.example:5432/postgres?ssl=require",
        ),
        ("postgresql+asyncpg://u:p@localhost:5432/clinia", "postgresql+asyncpg://u:p@localhost:5432/clinia"),
    ],
)
def test_database_url_accepts_managed_provider_formats(given: str, expected: str):
    assert Settings(_env_file=None, database_url=given).database_url == expected


def test_production_refuses_default_or_short_jwt_secret():
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, app_env="production")
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, app_env="production", jwt_secret="curto")
    assert Settings(_env_file=None, app_env="production", jwt_secret="x" * 32).app_env == "production"
    # Fora de produção o padrão continua valendo, para o desenvolvimento local.
    assert Settings(_env_file=None).jwt_secret == "change-me-in-production"
