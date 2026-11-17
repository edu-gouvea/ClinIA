"""Testes unitários de segurança: hashing e JWT."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest

from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)


def _mock_settings(
    secret: str = "a-secret-with-at-least-32-characters!!",
    minutes: int = 30,
    days: int = 7,
):
    s = MagicMock()
    s.jwt_secret = secret
    s.jwt_access_minutes = minutes
    s.jwt_refresh_days = days
    return s


def _mock_user(role: str = "admin", clinic_id=None):
    u = MagicMock()
    u.id = uuid4()
    u.clinic_id = clinic_id or uuid4()
    u.role = role
    return u


def test_hash_and_verify():
    hashed = hash_password("my-secret-pass")
    assert verify_password("my-secret-pass", hashed)


def test_verify_wrong_password():
    hashed = hash_password("correct")
    assert not verify_password("wrong", hashed)


def test_access_token_contains_expected_claims():
    settings = _mock_settings()
    user = _mock_user()
    token = create_access_token(user, settings)
    payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    assert payload["sub"] == str(user.id)
    assert payload["type"] == "access"
    assert payload["role"] == user.role
    assert payload["clinic_id"] == str(user.clinic_id)


def test_expired_token_raises():
    settings = _mock_settings()
    user = _mock_user()
    payload = {
        "sub": str(user.id),
        "clinic_id": str(user.clinic_id),
        "role": user.role,
        "type": "access",
        "exp": datetime.now(UTC) - timedelta(seconds=1),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(token, settings)


def test_invalid_token_raises():
    settings = _mock_settings()
    with pytest.raises(jwt.InvalidTokenError):
        decode_token("not.a.valid.token", settings)


def test_jwt_secret_too_short_raises_outside_test():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="JWT_SECRET"):
        from app.core.config import Settings

        Settings(app_env="production", jwt_secret="short", _env_file=None)  # type: ignore[call-arg]


def test_jwt_secret_short_ok_in_test():
    from app.core.config import Settings

    s = Settings(app_env="test", jwt_secret="short", _env_file=None)  # type: ignore[call-arg]
    assert s.jwt_secret == "short"
