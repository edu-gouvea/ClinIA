"""Tabela explícita de transições de status de agendamento."""

from app.models.appointment import AppointmentStatus

TRANSITIONS: dict[str, dict[str, str]] = {
    AppointmentStatus.PENDING: {
        "confirm": AppointmentStatus.CONFIRMED,
        "reject": AppointmentStatus.REJECTED,
        "cancel": AppointmentStatus.CANCELLED,
    },
    AppointmentStatus.CONFIRMED: {
        "cancel": AppointmentStatus.CANCELLED,
        "complete": AppointmentStatus.COMPLETED,
        "no_show": AppointmentStatus.NO_SHOW,
    },
}


class InvalidTransitionError(Exception):
    def __init__(self, current: str, action: str) -> None:
        self.current = current
        self.action = action
        super().__init__(f"Transição inválida: {current!r} --{action}--> ?")


def apply_transition(current_status: str, action: str) -> str:
    """Retorna o novo status ou lança InvalidTransitionError."""
    transitions = TRANSITIONS.get(current_status, {})
    if action not in transitions:
        raise InvalidTransitionError(current_status, action)
    return transitions[action]
