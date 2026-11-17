"""Máquina de estados de agendamento."""

from __future__ import annotations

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
        super().__init__(f"Transição inválida: {action!r} a partir do status {current!r}.")
        self.current = current
        self.action = action


def apply_transition(current_status: str, action: str) -> str:
    allowed = TRANSITIONS.get(current_status, {})
    if action not in allowed:
        raise InvalidTransitionError(current_status, action)
    return allowed[action]
