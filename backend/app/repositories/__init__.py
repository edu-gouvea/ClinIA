"""Repositórios de acesso a dados — sempre filtrados por clinic_id."""

from app.repositories.appointment import AppointmentRepository, appointment_repo
from app.repositories.audit import AuditLogRepository, audit_repo
from app.repositories.availability import (
    AvailabilityBlockRepository,
    AvailabilityRuleRepository,
    availability_block_repo,
    availability_rule_repo,
)
from app.repositories.clinic import ClinicRepository, clinic_repo
from app.repositories.conversation import ConversationRepository, conversation_repo
from app.repositories.handoff import HumanHandoffRepository, handoff_repo
from app.repositories.insurance import InsuranceRepository, insurance_repo
from app.repositories.knowledge import KnowledgeDocumentRepository, knowledge_repo
from app.repositories.message import MessageRepository, message_repo
from app.repositories.patient import PatientRepository, patient_repo
from app.repositories.professional import ProfessionalRepository, professional_repo
from app.repositories.specialty import SpecialtyRepository, specialty_repo
from app.repositories.user import UserRepository, user_repo

__all__ = [
    "AppointmentRepository",
    "appointment_repo",
    "AuditLogRepository",
    "audit_repo",
    "AvailabilityBlockRepository",
    "AvailabilityRuleRepository",
    "availability_block_repo",
    "availability_rule_repo",
    "ClinicRepository",
    "clinic_repo",
    "ConversationRepository",
    "conversation_repo",
    "HumanHandoffRepository",
    "handoff_repo",
    "InsuranceRepository",
    "insurance_repo",
    "KnowledgeDocumentRepository",
    "knowledge_repo",
    "MessageRepository",
    "message_repo",
    "PatientRepository",
    "patient_repo",
    "ProfessionalRepository",
    "professional_repo",
    "SpecialtyRepository",
    "specialty_repo",
    "UserRepository",
    "user_repo",
]
