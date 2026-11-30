"""Baseline: database/schema.sql (esquema aprovado do integrante 5).

Revision ID: 0001
Revises:
"""

from alembic import op
from app.core.sql_migrations import run_sql_file

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0001_baseline.sql")
    op.execute("SET search_path TO public")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS clinia CASCADE")
