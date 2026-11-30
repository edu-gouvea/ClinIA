#!/usr/bin/env bash
# Backend for the full-stack browser tests: a fresh database (migrations + seed) and the API
# with the real Gemini provider pointed at the scripted stand-in (fake-gemini.mjs).
set -euo pipefail
cd "$(dirname "$0")/../../backend"
if [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; else PYTHON=python; fi

export APP_ENV=development
export DATABASE_URL="${E2E_DATABASE_URL:-postgresql+asyncpg://postgres:postgres@localhost:5432/clinia_e2e}"
export JWT_SECRET="${JWT_SECRET:-e2e-only-secret-not-for-production-use}"
export CORS_ORIGINS="http://localhost:${E2E_WEB_PORT:-3100}"
export LOG_LEVEL=WARNING
export WHATSAPP_MODE=simulator
export AGENT_PROVIDER=gemini
export GEMINI_API_KEY=e2e-fake-key
export GEMINI_API_BASE_URL="http://localhost:${FAKE_GEMINI_PORT:-8099}"

# Drop and recreate the database so every run starts from the same seed.
"$PYTHON" - <<'PY'
import asyncio, os
import asyncpg
from sqlalchemy.engine import make_url

url = make_url(os.environ["DATABASE_URL"])
async def main():
    admin = await asyncpg.connect(host=url.host, port=url.port or 5432, user=url.username, password=url.password, database="postgres")
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await admin.close()
asyncio.run(main())
PY
"$PYTHON" -m alembic upgrade head
"$PYTHON" scripts/seed.py
exec "$PYTHON" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port "${E2E_API_PORT:-8001}"
