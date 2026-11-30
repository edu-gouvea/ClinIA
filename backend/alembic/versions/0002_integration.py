"""Integração: papel clinia_app, campos de canal/identidade, tabelas de IA.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
from app.core.sql_migrations import run_sql_file

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0002_integration.sql")
    op.execute("SET search_path TO public")


def downgrade() -> None:
    for statement in (
        "REVOKE ALL ON ALL TABLES IN SCHEMA clinia FROM clinia_app",
        "REVOKE USAGE ON SCHEMA clinia FROM clinia_app",
        "DROP TABLE clinia.ai_runs",
        "DROP TABLE clinia.assistant_entries",
        "DROP TABLE clinia.channel_messages",
        "DROP INDEX clinia.conversations_contact",
        "ALTER TABLE clinia.conversations DROP COLUMN contact_phone, DROP COLUMN channel",
        "ALTER TABLE clinia.messages DROP COLUMN attempts",
        "ALTER TABLE clinia.users DROP COLUMN last_login_at, DROP COLUMN job_title",
        "ALTER TABLE clinia.clinics DROP COLUMN whatsapp_phone_number_id, DROP COLUMN slug",
    ):
        op.execute(statement)
