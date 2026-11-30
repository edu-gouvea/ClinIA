"""Domínio: vínculo de especialidade inativável e histórico de capacidade.

Revision ID: 0003
Revises: 0002
"""

from alembic import op
from app.core.sql_migrations import run_sql_file

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0003_domain.sql")
    op.execute("SET search_path TO public")


def downgrade() -> None:
    op.execute("GRANT DELETE ON clinia.professional_specialties TO clinia_app")
    op.execute("DROP TABLE clinia.availability_snapshots")
    op.execute("ALTER TABLE clinia.professional_specialties DROP COLUMN active")
