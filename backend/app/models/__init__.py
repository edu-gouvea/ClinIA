"""Modelos SQLAlchemy — importar aqui garante que Base.metadata conhece todas as tabelas."""

from app.models.appointment import (  # noqa: F401
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    PaymentType,
)
from app.models.audit import AuditActorType, AuditLog  # noqa: F401
from app.models.availability import AvailabilityBlock, AvailabilityRule  # noqa: F401
from app.models.clinic import Clinic  # noqa: F401
from app.models.conversation import (  # noqa: F401
    Conversation,
    ConversationChannel,
    ConversationStatus,
    DeliveryStatus,
    HandoffRequestedBy,
    HumanHandoff,
    Message,
    MessageDirection,
    MessageSenderType,
)
from app.models.insurance import Insurance  # noqa: F401
from app.models.knowledge import KnowledgeCategory, KnowledgeDocument  # noqa: F401
from app.models.patient import Patient  # noqa: F401
from app.models.professional import Professional, professional_specialties  # noqa: F401
from app.models.specialty import Specialty  # noqa: F401
from app.models.user import User, UserRole  # noqa: F401
