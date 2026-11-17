"""Registro de todas as ferramentas do agente."""

from app.services.ai.tools.appointment_tools import (
    CancelMyAppointmentTool,
    CreateAppointmentRequestTool,
    ListMyAppointmentsTool,
    RescheduleMyAppointmentTool,
)
from app.services.ai.tools.clinic_tools import (
    CheckInsuranceTool,
    GetClinicInfoTool,
    ListInsurancesTool,
    ListProfessionalsTool,
    ListSpecialtiesTool,
)
from app.services.ai.tools.handoff_tool import TransferToHumanTool
from app.services.ai.tools.knowledge_tool import SearchKnowledgeTool
from app.services.ai.tools.patient_tools import RegisterPatientTool
from app.services.ai.tools.slot_tools import GetAvailableSlotsTool

ALL_TOOLS = [
    GetClinicInfoTool(),
    ListSpecialtiesTool(),
    ListProfessionalsTool(),
    ListInsurancesTool(),
    CheckInsuranceTool(),
    SearchKnowledgeTool(),
    GetAvailableSlotsTool(),
    RegisterPatientTool(),
    ListMyAppointmentsTool(),
    CreateAppointmentRequestTool(),
    CancelMyAppointmentTool(),
    RescheduleMyAppointmentTool(),
    TransferToHumanTool(),
]
