"""Banco gerenciado e cadastro pendente de pacientes.

- O dono do banco precisa ser membro de clinia_app para assumir o papel (SET ROLE). Superusuários
  dispensam isso; em bancos gerenciados (Supabase, Railway) o dono não é superusuário.
- ``patients.registration_pending``: contato novo do WhatsApp, ainda sem nome e convênio confirmados.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT clinia_app TO CURRENT_USER")
    op.execute("ALTER TABLE clinia.patients ADD COLUMN registration_pending boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE clinia.patients DROP COLUMN registration_pending")
