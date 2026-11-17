"""Repositório para Clinic."""

from app.models.clinic import Clinic
from app.repositories.base import BaseRepository


class ClinicRepository(BaseRepository[Clinic]):
    model = Clinic


clinic_repo = ClinicRepository()
