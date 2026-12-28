"""Pydantic models for inventory inputs and outputs."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from odoo_mcp.core.schemas import RecordRef


class _Model(BaseModel):
    """Base model ignoring unknown fields."""

    model_config = ConfigDict(extra="ignore")


class ProductSummary(_Model):
    """Summary view of a ``product.product`` record."""

    id: int
    name: str
    sku: str | None = None
    type: str | None = None
    is_storable: bool | None = None
    tracking: str | None = None
    list_price: float | None = None
    qty_available: float | None = None
    free_qty: float | None = None
    uom: RecordRef | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ProductDetail(ProductSummary):
    """Detailed view of a ``product.product`` record."""

    description: str | None = None
    barcode: str | None = None
    active: bool | None = None


class LotSummary(_Model):
    """Summary view of a ``stock.lot`` record."""

    id: int
    name: str
    product: RecordRef | None = None
    product_qty: float | None = None
    ref: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class StockLevel(_Model):
    """Aggregated stock quantity for a product and location."""

    product: RecordRef
    location: RecordRef
    lot: RecordRef | None = None
    quantity: float
    reserved_quantity: float
    available_quantity: float
    extra: dict[str, Any] = Field(default_factory=dict)


class Warehouse(_Model):
    """Summary view of a ``stock.warehouse`` record."""

    id: int
    name: str
    code: str | None = None
    stock_location: RecordRef | None = None


class Location(_Model):
    """Summary view of a ``stock.location`` record."""

    id: int
    name: str
    complete_name: str | None = None
    usage: str | None = None
    location: RecordRef | None = None
    warehouse: RecordRef | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class TransferSummary(_Model):
    """Summary view of a ``stock.picking`` record."""

    id: int
    name: str
    state: str | None = None
    origin: str | None = None
    partner: RecordRef | None = None
    picking_type: RecordRef | None = None
    source_location: RecordRef | None = None
    destination_location: RecordRef | None = None
    scheduled_date: str | None = None
    date_done: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class Move(_Model):
    """Summary view of a ``stock.move`` record."""

    id: int
    product: RecordRef | None = None
    product_uom_qty: float = 0.0
    quantity: float = 0.0
    state: str | None = None
    picked: bool = False
    location: RecordRef | None = None
    location_dest: RecordRef | None = None


class MoveLine(_Model):
    """Summary view of a ``stock.move.line`` record."""

    id: int
    product: RecordRef | None = None
    lot: RecordRef | None = None
    lot_name: str | None = None
    quantity: float = 0.0
    picked: bool = False
    location: RecordRef | None = None
    location_dest: RecordRef | None = None


class TransferDetail(TransferSummary):
    """Detailed view of a ``stock.picking`` record."""

    note: str | None = None
    moves: list[Move] = Field(default_factory=list)
    move_lines: list[MoveLine] = Field(default_factory=list)


class ModelField(_Model):
    """Metadata for a single model field."""

    name: str
    type: str | None = None
    string: str | None = None
    relation: str | None = None
    readonly: bool | None = None
    required: bool | None = None
    store: bool | None = None
    selection: list[tuple[str, str]] | None = None


class ModelDescription(_Model):
    """Field metadata description for an Odoo model."""

    model: str
    fields: list[ModelField]


class TransferLineInput(_Model):
    """One line of a transfer creation request."""

    product_id: int = Field(gt=0)
    quantity: float = Field(gt=0, allow_inf_nan=False)
    lot_id: int | None = Field(default=None, gt=0)
    lot_name: str | None = None
