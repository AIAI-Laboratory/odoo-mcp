"""Shared Pydantic schemas used across domain models and tools."""

from pydantic import BaseModel

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
MAX_BATCH_SIZE = 100


class RecordRef(BaseModel):
    """Reference to an Odoo record by id and display name."""

    id: int
    name: str


class Page[T](BaseModel):
    """Pagination envelope for list results."""

    items: list[T]
    total: int
    limit: int
    offset: int


class ModelInfo(BaseModel):
    """Basic information about an Odoo model."""

    model: str
    name: str
