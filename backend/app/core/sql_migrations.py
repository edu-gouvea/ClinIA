"""Executa arquivos .sql nas revisões: o asyncpg aceita um comando por execução."""

from pathlib import Path

from alembic import op

SQL_DIR = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sql"


def split_statements(sql: str) -> list[str]:
    """Separa por ``;`` respeitando blocos ``$$ ... $$``, strings e comentários de linha."""
    statements: list[str] = []
    current: list[str] = []
    i, n = 0, len(sql)
    in_dollar = in_quote = False
    while i < n:
        ch = sql[i]
        if not in_quote and sql.startswith("$$", i):
            in_dollar = not in_dollar
            current.append("$$")
            i += 2
            continue
        if not in_dollar and ch == "'":
            in_quote = not in_quote
        elif not in_dollar and not in_quote and sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end
            continue
        elif not in_dollar and not in_quote and ch == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def run_sql_file(name: str) -> None:
    bind = op.get_bind()
    for statement in split_statements((SQL_DIR / name).read_text(encoding="utf-8")):
        bind.exec_driver_sql(statement)
