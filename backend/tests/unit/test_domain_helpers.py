"""Funções puras do domínio: intervalos, telefones, tokens e mapeamento de erros do banco."""

import uuid
from datetime import date

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ServiceUnavailableError,
    UnauthorizedError,
    ValidationError,
    from_database_error,
)
from app.core.security import create_token, decode_token
from app.services.context import display_phone, format_time, js_weekday, national_phone, parse_time
from app.services.registry import validate_hours
from app.services.scheduling.availability import merge, subtract


def test_merge_and_subtract_intervals():
    assert merge([(600, 720), (480, 600), (800, 900)]) == [(480, 720), (800, 900)]
    assert subtract([(480, 720)], [(540, 600)]) == [(480, 540), (600, 720)]
    assert subtract([(480, 720)], [(400, 800)]) == []
    assert subtract([(480, 720)], [(720, 800)]) == [(480, 720)]


def test_time_and_phone_helpers():
    assert parse_time("08:30") == 510 and format_time(510) == "08:30"
    assert js_weekday(date(2026, 3, 8)) == 0  # domingo
    assert national_phone("+55 (81) 98888-1234") == "81988881234"
    assert national_phone("(81) 3333-4444") == "8133334444"
    assert display_phone("81988881234") == "(81) 98888-1234"
    assert display_phone("8133334444") == "(81) 3333-4444"


def test_validate_hours():
    validate_hours([(1, "08:00", "12:00"), (1, "12:00", "18:00"), (2, "08:00", "12:00")])
    for bad in ([(1, "12:00", "08:00")], [(7, "08:00", "09:00")], [(1, "08:00", "12:00"), (1, "11:00", "13:00")]):
        with pytest.raises(ValidationError):
            validate_hours(bad)


def test_tokens_carry_kind_and_reject_tampering():
    settings = Settings(jwt_secret="segredo-de-teste-com-mais-de-32-bytes!!", _env_file=None)
    user, clinic = uuid.uuid4(), uuid.uuid4()
    claims = decode_token(settings, create_token(settings, "access", user, clinic), "access")
    assert (claims.user_id, claims.clinic_id) == (user, clinic)
    other = Settings(jwt_secret="outro-segredo-de-teste-com-mais-de-32-bytes", _env_file=None)
    for token, kind in [
        (create_token(settings, "refresh", user, clinic), "access"),
        (create_token(other, "access", user, clinic), "access"),
        ("nada", "access"),
    ]:
        with pytest.raises(UnauthorizedError):
            decode_token(settings, token, kind)


class _PgError(Exception):
    def __init__(self, sqlstate: str, message: str = "") -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "message", "expected"),
    [
        ("23P01", 'conflicting key value violates exclusion constraint "professional_no_overlap"', ConflictError),
        ("23505", "duplicate key", ConflictError),
        ("23503", "foreign key", ValidationError),
        ("40001", "serialization failure", ServiceUnavailableError),
    ],
)
def test_database_errors_map_to_the_contract(sqlstate, message, expected):
    error = from_database_error(DBAPIError("stmt", {}, _PgError(sqlstate, message)))
    assert type(error) is expected
    if sqlstate == "23P01":
        assert "profissional" in error.message and error.details == {"field": "start"}
