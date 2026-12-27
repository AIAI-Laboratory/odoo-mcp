"""Shared Pydantic schemas used across domain models and tools."""

from pydantic import BaseModel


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
