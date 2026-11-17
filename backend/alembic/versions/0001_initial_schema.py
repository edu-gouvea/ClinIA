"""Initial schema — todas as tabelas, extensões, índices e restrições.

Revision ID: 0001
Revises:
Create Date: 2026-11-17
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Extensões e configuração de busca full-text
    # ------------------------------------------------------------------
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute(
        "CREATE TEXT SEARCH CONFIGURATION pt_unaccent (COPY = pg_catalog.portuguese)"
    )
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION pt_unaccent "
        "ALTER MAPPING FOR hword, hword_part, word "
        "WITH unaccent, portuguese_stem"
    )

    # ------------------------------------------------------------------
    # clinics
    # ------------------------------------------------------------------
    op.create_table(
        "clinics",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("timezone", sa.String(60), nullable=False, server_default="America/Sao_Paulo"),
        sa.Column("address", sa.Text, nullable=True),
        sa.Column("phone", sa.String(30), nullable=True),
        sa.Column("whatsapp_phone_number_id", sa.String(100), nullable=True),
        sa.Column("settings", JSONB, nullable=False, server_default=sa.text(
            "'{\"min_booking_notice_hours\": 2, \"min_cancel_notice_hours\": 24,"
            " \"booking_window_days\": 30, \"privacy_notice_text\": null,"
            " \"handoff_message_text\": null}'"
        )),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("slug", name="uq_clinics_slug"),
        sa.UniqueConstraint("whatsapp_phone_number_id", name="uq_clinics_whatsapp_phone_number_id"),
    )

    # ------------------------------------------------------------------
    # users
    # ------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint(
            "role IN ('superadmin', 'admin', 'attendant', 'professional')",
            name="ck_users_role",
        ),
    )
    op.create_index("ix_users_clinic_id", "users", ["clinic_id"])

    # ------------------------------------------------------------------
    # specialties
    # ------------------------------------------------------------------
    op.create_table(
        "specialties",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("clinic_id", "name", name="uq_specialties_clinic_id_name"),
    )
    op.create_index("ix_specialties_clinic_id", "specialties", ["clinic_id"])

    # ------------------------------------------------------------------
    # professionals
    # ------------------------------------------------------------------
    op.create_table(
        "professionals",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("registration_number", sa.String(50), nullable=True),
        sa.Column("bio", sa.String(2000), nullable=True),
        sa.Column("color", sa.String(7), nullable=False, server_default=sa.text("'#397e67'")),
        sa.Column("appointment_duration_minutes", sa.Integer, nullable=False, server_default=sa.text("30")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", name="uq_professionals_user_id"),
        sa.CheckConstraint(
            "appointment_duration_minutes >= 10 AND appointment_duration_minutes <= 240",
            name="ck_professionals_duration_range",
        ),
    )
    op.create_index("ix_professionals_clinic_id", "professionals", ["clinic_id"])

    # ------------------------------------------------------------------
    # professional_specialties
    # ------------------------------------------------------------------
    op.create_table(
        "professional_specialties",
        sa.Column("professional_id", sa.UUID(as_uuid=True), sa.ForeignKey("professionals.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("specialty_id", sa.UUID(as_uuid=True), sa.ForeignKey("specialties.id", ondelete="CASCADE"), primary_key=True),
    )

    # ------------------------------------------------------------------
    # insurances
    # ------------------------------------------------------------------
    op.create_table(
        "insurances",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("clinic_id", "name", name="uq_insurances_clinic_id_name"),
    )
    op.create_index("ix_insurances_clinic_id", "insurances", ["clinic_id"])

    # ------------------------------------------------------------------
    # availability_rules
    # ------------------------------------------------------------------
    op.create_table(
        "availability_rules",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("professional_id", sa.UUID(as_uuid=True), sa.ForeignKey("professionals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weekday", sa.SmallInteger, nullable=False),
        sa.Column("start_time", sa.Time, nullable=False),
        sa.Column("end_time", sa.Time, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("end_time > start_time", name="ck_availability_rules_end_after_start"),
        sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_availability_rules_weekday_range"),
    )
    op.create_index("ix_availability_rules_clinic_id", "availability_rules", ["clinic_id"])
    op.create_index("ix_availability_rules_professional_id", "availability_rules", ["professional_id"])

    # ------------------------------------------------------------------
    # availability_blocks
    # ------------------------------------------------------------------
    op.create_table(
        "availability_blocks",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("professional_id", sa.UUID(as_uuid=True), sa.ForeignKey("professionals.id", ondelete="CASCADE"), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("created_by_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("ends_at > starts_at", name="ck_availability_blocks_ends_after_starts"),
    )
    op.create_index("ix_availability_blocks_clinic_id", "availability_blocks", ["clinic_id"])
    op.create_index("ix_availability_blocks_professional_id", "availability_blocks", ["professional_id"])

    # ------------------------------------------------------------------
    # patients
    # ------------------------------------------------------------------
    op.create_table(
        "patients",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(30), nullable=False),
        sa.Column("birth_date", sa.Date, nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("privacy_notice_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("clinic_id", "phone", name="uq_patients_clinic_id_phone"),
    )
    op.create_index("ix_patients_clinic_id_phone", "patients", ["clinic_id", "phone"])

    # ------------------------------------------------------------------
    # appointments
    # ------------------------------------------------------------------
    op.create_table(
        "appointments",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("patient_id", sa.UUID(as_uuid=True), sa.ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("professional_id", sa.UUID(as_uuid=True), sa.ForeignKey("professionals.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("specialty_id", sa.UUID(as_uuid=True), sa.ForeignKey("specialties.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("specialty_name", sa.String(100), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("payment_type", sa.String(20), nullable=False),
        sa.Column("insurance_id", sa.UUID(as_uuid=True), sa.ForeignKey("insurances.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("rescheduled_from_id", sa.UUID(as_uuid=True), sa.ForeignKey("appointments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("cancellation_reason", sa.Text, nullable=True),
        sa.Column("decided_by_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("ends_at > starts_at", name="ck_appointments_ends_after_starts"),
        sa.CheckConstraint(
            "insurance_id IS NOT NULL OR payment_type != 'insurance'",
            name="ck_appointments_insurance_required",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'rejected', 'cancelled', 'completed', 'no_show')",
            name="ck_appointments_status",
        ),
        sa.CheckConstraint(
            "payment_type IN ('insurance', 'private')",
            name="ck_appointments_payment_type",
        ),
        sa.CheckConstraint(
            "source IN ('agent', 'dashboard')",
            name="ck_appointments_source",
        ),
    )
    op.create_index("ix_appointments_clinic_professional_starts", "appointments", ["clinic_id", "professional_id", "starts_at"])
    op.create_index("ix_appointments_clinic_status", "appointments", ["clinic_id", "status"])
    op.create_index("ix_appointments_patient_id", "appointments", ["patient_id"])

    # Restrição de não-sobreposição (requer btree_gist)
    op.execute("""
        ALTER TABLE appointments
        ADD CONSTRAINT ex_appointments_no_overlap
        EXCLUDE USING gist (
            professional_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&
        ) WHERE (status IN ('pending', 'confirmed'))
    """)

    # ------------------------------------------------------------------
    # conversations
    # ------------------------------------------------------------------
    op.create_table(
        "conversations",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("contact_phone", sa.String(30), nullable=False),
        sa.Column("contact_name", sa.String(255), nullable=True),
        sa.Column("patient_id", sa.UUID(as_uuid=True), sa.ForeignKey("patients.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("assigned_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "channel IN ('simulator', 'whatsapp')",
            name="ck_conversations_channel",
        ),
        sa.CheckConstraint(
            "status IN ('bot', 'waiting_human', 'human', 'closed')",
            name="ck_conversations_status",
        ),
    )
    op.create_index("ix_conversations_clinic_status_last_message", "conversations", ["clinic_id", "status", "last_message_at"])
    op.create_index("ix_conversations_clinic_id", "conversations", ["clinic_id"])
    op.create_index("ix_conversations_patient_id", "conversations", ["patient_id"])

    # Índice único parcial — apenas uma conversa aberta por telefone+canal+clínica
    op.execute("""
        CREATE UNIQUE INDEX uq_conversations_open
        ON conversations (clinic_id, channel, contact_phone)
        WHERE (status <> 'closed')
    """)

    # ------------------------------------------------------------------
    # messages
    # ------------------------------------------------------------------
    op.create_table(
        "messages",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("conversation_id", sa.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("sender_type", sa.String(20), nullable=False),
        sa.Column("sender_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("delivery_status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "direction IN ('inbound', 'outbound')",
            name="ck_messages_direction",
        ),
        sa.CheckConstraint(
            "sender_type IN ('patient', 'agent', 'attendant', 'system')",
            name="ck_messages_sender_type",
        ),
        sa.CheckConstraint(
            "delivery_status IN ('pending', 'sent', 'delivered', 'read', 'failed')",
            name="ck_messages_delivery_status",
        ),
    )
    op.create_index("ix_messages_conversation_created", "messages", ["conversation_id", "created_at"])

    # Índice único parcial — deduplicação por external_id do WhatsApp
    op.execute("""
        CREATE UNIQUE INDEX uq_messages_external_id
        ON messages (clinic_id, external_id)
        WHERE (external_id IS NOT NULL)
    """)

    # ------------------------------------------------------------------
    # human_handoffs
    # ------------------------------------------------------------------
    op.create_table(
        "human_handoffs",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("conversation_id", sa.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("requested_by", sa.String(20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_by_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("returned_to_bot_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "requested_by IN ('agent', 'patient', 'attendant', 'system')",
            name="ck_human_handoffs_requested_by",
        ),
    )
    op.create_index("ix_human_handoffs_conversation_id", "human_handoffs", ["conversation_id"])
    op.create_index("ix_human_handoffs_clinic_id", "human_handoffs", ["clinic_id"])

    # ------------------------------------------------------------------
    # knowledge_documents
    # ------------------------------------------------------------------
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column(
            "search_vector",
            TSVECTOR,
            sa.Computed(
                "to_tsvector('pt_unaccent', coalesce(title, '') || ' ' || coalesce(content, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "category IN ('faq', 'policy', 'preparation', 'pricing', 'general')",
            name="ck_knowledge_documents_category",
        ),
    )
    op.create_index("ix_knowledge_documents_clinic_id", "knowledge_documents", ["clinic_id"])
    op.create_index(
        "ix_knowledge_documents_search_vector",
        "knowledge_documents",
        ["search_vector"],
        postgresql_using="gin",
    )

    # ------------------------------------------------------------------
    # audit_logs (imutável — sem updated_at)
    # ------------------------------------------------------------------
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("clinic_id", sa.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_type", sa.String(20), nullable=False),
        sa.Column("actor_user_id", sa.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.UUID(as_uuid=True), nullable=False),
        sa.Column("data", JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "actor_type IN ('user', 'agent', 'system')",
            name="ck_audit_logs_actor_type",
        ),
    )
    op.create_index("ix_audit_logs_clinic_created", "audit_logs", ["clinic_id", "created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("knowledge_documents")
    op.drop_table("human_handoffs")
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("appointments")
    op.drop_table("patients")
    op.drop_table("availability_blocks")
    op.drop_table("availability_rules")
    op.drop_table("professional_specialties")
    op.drop_table("insurances")
    op.drop_table("professionals")
    op.drop_table("specialties")
    op.drop_table("users")
    op.drop_table("clinics")

    op.execute("DROP TEXT SEARCH CONFIGURATION IF EXISTS pt_unaccent")
    op.execute("DROP EXTENSION IF EXISTS unaccent")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
