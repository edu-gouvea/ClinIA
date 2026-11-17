"""Repositório para Insurance."""

from app.models.insurance import Insurance
from app.repositories.base import BaseRepository


class InsuranceRepository(BaseRepository[Insurance]):
    model = Insurance


insurance_repo = InsuranceRepository()
