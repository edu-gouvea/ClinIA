"""Repositório para HumanHandoff."""

from app.models.conversation import HumanHandoff
from app.repositories.base import BaseRepository


class HumanHandoffRepository(BaseRepository[HumanHandoff]):
    model = HumanHandoff


handoff_repo = HumanHandoffRepository()
