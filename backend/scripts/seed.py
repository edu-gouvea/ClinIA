"""Popula o banco com a clínica de demonstração. Uso: ``make seed``."""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import get_session_factory  # noqa: E402
from app.seed import DEFAULT_PASSWORD, USERS, seed_demo  # noqa: E402


async def main() -> None:
    password = os.environ.get("SEED_PASSWORD", DEFAULT_PASSWORD)
    async with get_session_factory()() as session:
        clinic_id = await seed_demo(session, password=password)
        await session.commit()
    if clinic_id is None:
        print("Clínica de demonstração já existe; nada a fazer.")
        return
    print(f"Clínica de demonstração criada ({clinic_id}).")
    for _key, name, email, role, _title in USERS:
        print(f"  {role:<9} {email}  ({name})")
    print("Senha: valor de SEED_PASSWORD (padrão em app/seed.py).")


if __name__ == "__main__":
    asyncio.run(main())
