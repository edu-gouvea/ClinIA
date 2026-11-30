"""Hierarquia de erros de domínio e handlers FastAPI."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request  # noqa: TC002
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError

from app.core.logging import get_logger

logger = get_logger(__name__)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    status_code: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str = "Erro interno do servidor.",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_response(self) -> JSONResponse:
        return JSONResponse(
            status_code=self.status_code,
            content={
                "error": {"code": self.code, "message": self.message, "details": self.details}
            },
        )


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"

    def __init__(self, message: str = "Recurso não encontrado.", **kw: Any) -> None:
        super().__init__(message, **kw)


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"

    def __init__(self, message: str = "Conflito com o estado atual do recurso.", **kw: Any) -> None:
        super().__init__(message, **kw)


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"

    def __init__(self, message: str = "Acesso não autorizado.", **kw: Any) -> None:
        super().__init__(message, **kw)


class BusinessRuleError(AppError):
    status_code = 422
    code = "BUSINESS_RULE_VIOLATION"

    def __init__(self, message: str = "Regra de negócio violada.", **kw: Any) -> None:
        super().__init__(message, **kw)


class ValidationError(AppError):
    """Entrada viola uma regra; ``field`` aponta o campo a corrigir."""

    status_code = 422
    code = "VALIDATION_ERROR"

    def __init__(self, message: str = "Dados de entrada inválidos.", field: str | None = None) -> None:
        super().__init__(message, details={"field": field} if field else None)


class InvalidStateError(AppError):
    """O registro está em um estado que não permite a transição."""

    status_code = 409
    code = "INVALID_STATE"

    def __init__(self, message: str = "Transição não permitida.", **kw: Any) -> None:
        super().__init__(message, **kw)


class UnauthorizedError(AppError):
    status_code = 401
    code = "UNAUTHORIZED"

    def __init__(self, message: str = "Autenticação necessária.", **kw: Any) -> None:
        super().__init__(message, **kw)


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"

    def __init__(self, message: str = "Serviço temporariamente indisponível. Tente novamente.", **kw: Any) -> None:
        super().__init__(message, **kw)


def field_error(error: type[AppError], message: str, field: str | None = None) -> AppError:
    """Erro de domínio com o campo de formulário em ``details.field``."""
    return error(message, details={"field": field} if field else None)


# SQLSTATE do PostgreSQL → erro do contrato (docs/banco/decisoes-e-integracao.md).
_OVERLAP_MESSAGES = {
    "professional_no_overlap": "O profissional já tem um compromisso neste intervalo. Escolha outro horário.",
    "patient_no_overlap": "O paciente já tem uma consulta neste intervalo. Escolha outro horário.",
}


def from_database_error(exc: DBAPIError) -> AppError:
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    text_ = str(original)
    if sqlstate == "23P01":
        message = next((m for name, m in _OVERLAP_MESSAGES.items() if name in text_), "Horário já ocupado.")
        return field_error(ConflictError, message, "start")
    if sqlstate == "23505":
        return ConflictError("Já existe um registro com estes dados.")
    if sqlstate in ("23503", "23514", "23502"):
        return ValidationError("Os dados informados não são válidos para este registro.")
    if sqlstate in ("40001", "40P01", "55P03"):
        return ServiceUnavailableError()
    logger.error("database_error", sqlstate=sqlstate, exc_info=exc)
    return AppError()


def _error_body(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def _first_field(exc: RequestValidationError) -> str | None:
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
        if location:
            return location[-1]
    return None


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return exc.to_response()

    @app.exception_handler(DBAPIError)
    async def database_error_handler(request: Request, exc: DBAPIError) -> JSONResponse:
        return from_database_error(exc).to_response()

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_body(
                "VALIDATION_ERROR",
                "Dados de entrada inválidos.",
                {"field": _first_field(exc), "errors": jsonable_encoder(exc.errors(), exclude={"ctx", "input"})},
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_exception", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=_error_body("INTERNAL_ERROR", "Erro interno do servidor."),
        )
