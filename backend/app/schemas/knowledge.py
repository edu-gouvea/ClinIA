"""Schemas para KnowledgeDocument."""

import uuid

from pydantic import Field

from app.schemas.base import APISchema


class KnowledgeDocumentOut(APISchema):
    id: uuid.UUID
    title: str
    category: str
    content: str
    is_active: bool


class KnowledgeDocumentCreate(APISchema):
    title: str = Field(..., min_length=1, max_length=255)
    category: str
    content: str = Field(..., min_length=1)
    is_active: bool = True


class KnowledgeDocumentUpdate(APISchema):
    title: str | None = Field(None, min_length=1, max_length=255)
    category: str | None = None
    content: str | None = None
    is_active: bool | None = None


class KnowledgeSearchItem(APISchema):
    id: uuid.UUID
    title: str
    category: str
    headline: str
