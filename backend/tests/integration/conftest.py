"""Fixtures de integração para Fase 3: usuários e clínicas."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import hash_password
from app.models.clinic import Clinic
from app.models.user import User, UserRole

TEST_PASSWORD = "password123"


@pytest_asyncio.fixture
async def clinic_a(db_session: AsyncSession) -> Clinic:
    clinic = Clinic(
        name="Clínica Alpha",
        slug=f"alpha-{uuid4().hex[:8]}",
        timezone="America/Sao_Paulo",
    )
    db_session.add(clinic)
    await db_session.flush()
    return clinic


@pytest_asyncio.fixture
async def clinic_b(db_session: AsyncSession) -> Clinic:
    clinic = Clinic(
        name="Clínica Beta",
        slug=f"beta-{uuid4().hex[:8]}",
        timezone="America/Sao_Paulo",
    )
    db_session.add(clinic)
    await db_session.flush()
    return clinic


@pytest_asyncio.fixture
async def admin_user(db_session: AsyncSession, clinic_a: Clinic) -> User:
    user = User(
        clinic_id=clinic_a.id,
        name="Admin Teste",
        email=f"admin-{uuid4().hex[:6]}@test.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=UserRole.ADMIN,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def attendant_user(db_session: AsyncSession, clinic_a: Clinic) -> User:
    user = User(
        clinic_id=clinic_a.id,
        name="Atendente Teste",
        email=f"att-{uuid4().hex[:6]}@test.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=UserRole.ATTENDANT,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def professional_user(db_session: AsyncSession, clinic_a: Clinic) -> User:
    user = User(
        clinic_id=clinic_a.id,
        name="Profissional Teste",
        email=f"prof-{uuid4().hex[:6]}@test.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=UserRole.PROFESSIONAL,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def superadmin_user(db_session: AsyncSession) -> User:
    user = User(
        clinic_id=None,
        name="Super Admin",
        email=f"super-{uuid4().hex[:6]}@clinia.dev",
        password_hash=hash_password(TEST_PASSWORD),
        role=UserRole.SUPERADMIN,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def admin_b(db_session: AsyncSession, clinic_b: Clinic) -> User:
    user = User(
        clinic_id=clinic_b.id,
        name="Admin Beta",
        email=f"admin-b-{uuid4().hex[:6]}@test.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=UserRole.ADMIN,
    )
    db_session.add(user)
    await db_session.flush()
    return user


def make_token(user: User, settings: Settings, token_type: str = "access") -> str:
    now = datetime.now(UTC)
    if token_type == "expired":
        exp = now - timedelta(seconds=1)
        payload_type = "access"
    else:
        minutes = settings.jwt_access_minutes if token_type == "access" else settings.jwt_refresh_days * 1440
        exp = now + timedelta(minutes=minutes)
        payload_type = token_type
    payload = {
        "sub": str(user.id),
        "clinic_id": str(user.clinic_id) if user.clinic_id else None,
        "role": user.role,
        "type": payload_type,
        "iat": now,
        "exp": exp,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def auth_headers(user: User, settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(user, settings)}"}
