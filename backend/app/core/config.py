"""Configuração da aplicação via variáveis de ambiente (Pydantic Settings).

Cada frente acrescenta aqui o seu bloco de variáveis, sempre com entrada
correspondente em ``.env.example``.
"""

from enum import Enum
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class WhatsAppMode(str, Enum):
    SIMULATOR = "simulator"
    CLOUD = "cloud"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Aplicação ---
    app_name: str = "ClinIA"
    app_env: Literal["development", "staging", "production", "test"] = "development"

    # --- Banco de dados ---
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/clinia"
    test_database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/clinia_test"

    # --- JWT ---
    jwt_secret: SecretStr = SecretStr("change-me-in-production")
    jwt_access_minutes: int = 30
    jwt_refresh_days: int = 7

    # --- CORS ---
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # --- Logs ---
    log_level: str = "INFO"

    # --- CRM ---
    caminho_do_crm: str = ""

    # --- Agente de IA ---
    # "fake" não chama rede: respostas roteirizadas, para testes e desenvolvimento sem chave.
    agent_provider: Literal["fake", "gemini"] = "fake"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com"
    agent_timeout_seconds: float = 30.0
    agent_max_steps: int = 8
    agent_history_messages: int = 30

    # --- WhatsApp / Integrações ---
    whatsapp_mode: WhatsAppMode = WhatsAppMode.SIMULATOR
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_graph_version: str = ""
    whatsapp_api_base_url: str = "https://graph.facebook.com"
    whatsapp_http_timeout_seconds: float = 10.0
    whatsapp_send_max_attempts: int = 3
    # None = habilitado apenas quando WHATSAPP_MODE=simulator
    simulator_enabled: bool | None = None

    @property
    def simulator_active(self) -> bool:
        if self.simulator_enabled is not None:
            return self.simulator_enabled
        return self.whatsapp_mode is WhatsAppMode.SIMULATOR

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v  # type: ignore[return-value]

    @field_validator("database_url", "test_database_url", mode="before")
    @classmethod
    def _ensure_asyncpg(cls, v: str) -> str:
        """Aceita a URL como os provedores gerenciados entregam (Supabase, Railway)."""
        v = v.strip()  # espaço colado no painel vira parte do nome do banco (erro 3D000)
        for scheme in ("postgresql://", "postgres://"):
            if v.startswith(scheme):
                v = v.replace(scheme, "postgresql+asyncpg://", 1)
        # O asyncpg usa ``ssl=``; ``sslmode=`` é do libpq e faria a conexão falhar.
        return v.replace("?sslmode=", "?ssl=").replace("&sslmode=", "&ssl=")

    @field_validator("simulator_enabled", mode="before")
    @classmethod
    def _empty_is_none(cls, v: object) -> object:
        return None if v == "" else v

    @model_validator(mode="after")
    def _require_production_secrets(self) -> "Settings":
        """Em produção a API não sobe com o segredo padrão nem com um segredo curto."""
        secret = self.jwt_secret.get_secret_value()
        if self.app_env == "production" and (
            secret == "change-me-in-production" or len(secret) < 32
        ):
            raise ValueError("APP_ENV=production exige JWT_SECRET próprio, com 32 caracteres ou mais")
        return self

    @model_validator(mode="after")
    def _require_cloud_credentials(self) -> "Settings":
        if self.whatsapp_mode is not WhatsAppMode.CLOUD:
            return self
        required = {
            "WHATSAPP_ACCESS_TOKEN": self.whatsapp_access_token.get_secret_value(),
            "WHATSAPP_PHONE_NUMBER_ID": self.whatsapp_phone_number_id,
            "WHATSAPP_APP_SECRET": self.whatsapp_app_secret.get_secret_value(),
            "WHATSAPP_VERIFY_TOKEN": self.whatsapp_verify_token.get_secret_value(),
            "WHATSAPP_GRAPH_VERSION": self.whatsapp_graph_version,
        }
        missing = [name for name, value in required.items() if not value.strip()]
        if missing:
            raise ValueError(f"WHATSAPP_MODE=cloud exige as variáveis: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
