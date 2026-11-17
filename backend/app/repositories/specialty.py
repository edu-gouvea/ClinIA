"""Repositório para Specialty."""

from app.models.specialty import Specialty
from app.repositories.base import BaseRepository


class SpecialtyRepository(BaseRepository[Specialty]):
    model = Specialty


specialty_repo = SpecialtyRepository()
