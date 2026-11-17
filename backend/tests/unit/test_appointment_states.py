"""Testes unitários da máquina de estados de agendamento."""

import pytest

from app.models.appointment import AppointmentStatus
from app.services.scheduling.appointment_states import InvalidTransitionError, apply_transition


def test_pending_confirm():
    assert apply_transition(AppointmentStatus.PENDING, "confirm") == AppointmentStatus.CONFIRMED


def test_pending_reject():
    assert apply_transition(AppointmentStatus.PENDING, "reject") == AppointmentStatus.REJECTED


def test_pending_cancel():
    assert apply_transition(AppointmentStatus.PENDING, "cancel") == AppointmentStatus.CANCELLED


def test_confirmed_cancel():
    assert apply_transition(AppointmentStatus.CONFIRMED, "cancel") == AppointmentStatus.CANCELLED


def test_confirmed_complete():
    assert apply_transition(AppointmentStatus.CONFIRMED, "complete") == AppointmentStatus.COMPLETED


def test_confirmed_no_show():
    assert apply_transition(AppointmentStatus.CONFIRMED, "no_show") == AppointmentStatus.NO_SHOW


def test_pending_complete_raises():
    with pytest.raises(InvalidTransitionError) as exc_info:
        apply_transition(AppointmentStatus.PENDING, "complete")
    assert exc_info.value.current == AppointmentStatus.PENDING
    assert exc_info.value.action == "complete"


def test_pending_no_show_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.PENDING, "no_show")


def test_confirmed_confirm_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.CONFIRMED, "confirm")


def test_rejected_cancel_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.REJECTED, "cancel")


def test_cancelled_confirm_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.CANCELLED, "confirm")


def test_completed_cancel_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.COMPLETED, "cancel")


def test_no_show_confirm_raises():
    with pytest.raises(InvalidTransitionError):
        apply_transition(AppointmentStatus.NO_SHOW, "confirm")


def test_invalid_transition_error_message():
    with pytest.raises(InvalidTransitionError) as exc_info:
        apply_transition(AppointmentStatus.CANCELLED, "confirm")
    assert "cancelled" in str(exc_info.value)
    assert "confirm" in str(exc_info.value)
