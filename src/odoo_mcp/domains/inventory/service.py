"""Inventory service: business logic for product, lot and stock reads."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from odoo_mcp.core.client import OdooClient
from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.core.schemas import Page, RecordRef
from odoo_mcp.domains.inventory.models import (
    Location,
    LotSummary,
    ModelDescription,
    ModelField,
    Move,
    MoveLine,
    ProductDetail,
    ProductSummary,
    StockLevel,
    TransferDetail,
    TransferLineInput,
    TransferSummary,
    Warehouse,
)

ALLOWED_MODELS = frozenset(
    {
        "product.product",
        "product.template",
        "stock.quant",
        "stock.picking",
        "stock.move",
        "stock.move.line",
        "stock.lot",
        "stock.warehouse",
        "stock.location",
        "stock.picking.type",
        "uom.uom",
    }
)

_FIELDS_GET_ATTRIBUTES = [
    "string",
    "type",
    "relation",
    "readonly",
    "required",
    "store",
    "selection",
]

_PRODUCT_CORE_FIELDS = [
    "id",
    "name",
    "default_code",
    "type",
    "is_storable",
    "tracking",
    "list_price",
    "qty_available",
    "free_qty",
    "uom_id",
]

_PRODUCT_DETAIL_FIELDS = [
    *_PRODUCT_CORE_FIELDS,
    "description",
    "barcode",
    "active",
]

_LOT_CORE_FIELDS = ["id", "name", "product_id", "product_qty", "ref"]

_QUANT_CORE_FIELDS = [
    "id",
    "product_id",
    "location_id",
    "lot_id",
    "quantity",
    "reserved_quantity",
]

_WAREHOUSE_FIELDS = ["id", "name", "code", "lot_stock_id"]

_LOCATION_CORE_FIELDS = [
    "id",
    "name",
    "complete_name",
    "usage",
    "location_id",
    "warehouse_id",
]

_PICKING_CORE_FIELDS = [
    "id",
    "name",
    "state",
    "origin",
    "partner_id",
    "picking_type_id",
    "location_id",
    "location_dest_id",
    "scheduled_date",
    "date_done",
]

_PICKING_DETAIL_FIELDS = [*_PICKING_CORE_FIELDS, "note"]

_MOVE_CORE_FIELDS = [
    "id",
    "product_id",
    "product_uom_qty",
    "quantity",
    "state",
    "picked",
    "location_id",
    "location_dest_id",
]

_MOVE_LINE_CORE_FIELDS = [
    "id",
    "product_id",
    "lot_id",
    "lot_name",
    "quantity",
    "picked",
    "location_id",
    "location_dest_id",
]

_MANAGED_EXTRA_FIELDS = frozenset(
    {
        "id",
        "type",
        "is_storable",
        "tracking",
        "uom_id",
        "active",
        "state",
        "company_id",
        "name",
        "default_code",
        "list_price",
        "description",
    }
)

_ALLOWED_EXTRA_VALUE_TYPES = frozenset(
    {
        "char",
        "text",
        "integer",
        "float",
        "boolean",
        "date",
        "datetime",
        "selection",
        "many2one",
    }
)


def _ref(value: Any) -> RecordRef | None:
    """Convert an Odoo many2one value to a :class:`RecordRef`.

    Args:
        value: Raw Odoo value, typically ``[id, name]``.

    Returns:
        A ``RecordRef`` for a ``[id, name]`` pair, otherwise ``None``.
    """
    ref_id = _ref_id(value)
    if ref_id is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return RecordRef(id=ref_id, name=str(value[1]))
    return None


def _ref_id(value: Any) -> int | None:
    """Extract the id from an Odoo many2one value.

    Args:
        value: Raw Odoo value, typically ``[id, name]``.

    Returns:
        The integer id, or ``None`` when no valid id is present.
    """
    if isinstance(value, (list, tuple)) and value:
        raw_id = value[0]
        if isinstance(raw_id, int) and not isinstance(raw_id, bool):
            return raw_id
    return None


def _has_reference(value: Any) -> bool:
    """Return whether an Odoo many2one value references a record.

    Args:
        value: Raw Odoo value, typically ``[id, name]`` or ``False``.

    Returns:
        ``True`` when the value carries a record id, otherwise ``False``.
    """
    if _ref_id(value) is not None:
        return True
    return isinstance(value, int) and not isinstance(value, bool)


def _first_id(value: Any) -> int:
    """Extract the first id from an Odoo create/search result.

    Args:
        value: Raw Odoo result holding an int or a non-empty list.

    Returns:
        The extracted integer id.

    Raises:
        OperationError: When no id can be extracted.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    ref_id = _ref_id(value)
    if ref_id is not None:
        return ref_id
    raise OperationError("Odoo returned no id")


def _str_or_none(value: Any) -> str | None:
    """Return ``value`` as a non-empty string or ``None``.

    Args:
        value: Raw Odoo value.

    Returns:
        The string value, or ``None`` for empty or non-string values.
    """
    if isinstance(value, str) and value:
        return value
    return None


def _float_or_none(value: Any) -> float | None:
    """Return ``value`` as a float or ``None``.

    Args:
        value: Raw Odoo value.

    Returns:
        The float value, or ``None`` for missing or non-numeric values.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _bool_or_none(value: Any) -> bool | None:
    """Return ``value`` as a bool or ``None``.

    Args:
        value: Raw Odoo value.

    Returns:
        The bool value, or ``None`` for non-bool values.
    """
    if isinstance(value, bool):
        return value
    return None


def _row_id(row: Mapping[str, Any]) -> int:
    """Extract the integer ``id`` from a raw Odoo row.

    Args:
        row: Raw Odoo row mapping.

    Returns:
        The integer id, or ``0`` when missing or non-integer.
    """
    row_id = row.get("id")
    if isinstance(row_id, int) and not isinstance(row_id, bool):
        return row_id
    return 0


def _float_or_zero(value: Any) -> float:
    """Return ``value`` as a float, defaulting missing values to ``0.0``.

    Args:
        value: Raw Odoo value.

    Returns:
        The float value, or ``0.0`` for missing or non-numeric values.
    """
    result = _float_or_none(value)
    return result if result is not None else 0.0


def _bool_or_false(value: Any) -> bool:
    """Return ``value`` as a bool, defaulting missing values to ``False``.

    Args:
        value: Raw Odoo value.

    Returns:
        The bool value, or ``False`` for missing or non-bool values.
    """
    return _bool_or_none(value) is True


def _extra_dict(
    metadata: Mapping[str, Mapping[str, Any]],
    extra_fields: Sequence[str],
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the normalized ``extra`` dict for a read model row.

    Args:
        metadata: Field metadata keyed by field name.
        extra_fields: Requested extra field names.
        row: Raw Odoo row mapping.

    Returns:
        Mapping of extra field names to normalized values.
    """
    extra: dict[str, Any] = {}
    for field in extra_fields:
        meta = metadata.get(field)
        meta_type = meta.get("type") if meta is not None else None
        if meta_type == "many2one":
            ref = _ref(row.get(field))
            extra[field] = ref.model_dump() if ref is not None else None
        else:
            extra[field] = row.get(field)
    return extra


def _product_kwargs(
    metadata: Mapping[str, Mapping[str, Any]],
    extra_fields: Sequence[str],
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """Build constructor kwargs for product models from a raw row.

    Args:
        metadata: Field metadata keyed by field name.
        extra_fields: Requested extra field names.
        row: Raw Odoo row mapping.

    Returns:
        Keyword arguments shared by ``ProductSummary`` and ``ProductDetail``.
    """
    row_id = row.get("id")
    return {
        "id": row_id if isinstance(row_id, int) and not isinstance(row_id, bool) else 0,
        "name": str(row.get("name") or ""),
        "sku": _str_or_none(row.get("default_code")),
        "type": _str_or_none(row.get("type")),
        "is_storable": _bool_or_none(row.get("is_storable")),
        "tracking": _str_or_none(row.get("tracking")),
        "list_price": _float_or_none(row.get("list_price")),
        "qty_available": _float_or_none(row.get("qty_available")),
        "free_qty": _float_or_none(row.get("free_qty")),
        "uom": _ref(row.get("uom_id")),
        "extra": _extra_dict(metadata, extra_fields, row),
    }


def _transfer_kwargs(
    metadata: Mapping[str, Mapping[str, Any]],
    extra_fields: Sequence[str],
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """Build constructor kwargs for transfer models from a raw row.

    Args:
        metadata: Field metadata keyed by field name.
        extra_fields: Requested extra field names.
        row: Raw Odoo row mapping.

    Returns:
        Keyword arguments shared by ``TransferSummary`` and
        ``TransferDetail``.
    """
    return {
        "id": _row_id(row),
        "name": str(row.get("name") or ""),
        "state": _str_or_none(row.get("state")),
        "origin": _str_or_none(row.get("origin")),
        "partner": _ref(row.get("partner_id")),
        "picking_type": _ref(row.get("picking_type_id")),
        "source_location": _ref(row.get("location_id")),
        "destination_location": _ref(row.get("location_dest_id")),
        "scheduled_date": _str_or_none(row.get("scheduled_date")),
        "date_done": _str_or_none(row.get("date_done")),
        "extra": _extra_dict(metadata, extra_fields, row),
    }


def _move_from_row(row: Mapping[str, Any]) -> Move:
    """Build a move model from a raw ``stock.move`` row.

    Args:
        row: Raw Odoo row mapping.

    Returns:
        The mapped move model with ``0.0``/``False`` defaults.
    """
    return Move(
        id=_row_id(row),
        product=_ref(row.get("product_id")),
        product_uom_qty=_float_or_zero(row.get("product_uom_qty")),
        quantity=_float_or_zero(row.get("quantity")),
        state=_str_or_none(row.get("state")),
        picked=_bool_or_false(row.get("picked")),
        location=_ref(row.get("location_id")),
        location_dest=_ref(row.get("location_dest_id")),
    )


def _move_line_from_row(row: Mapping[str, Any]) -> MoveLine:
    """Build a move line model from a raw ``stock.move.line`` row.

    Args:
        row: Raw Odoo row mapping.

    Returns:
        The mapped move line model with ``0.0``/``False`` defaults.
    """
    return MoveLine(
        id=_row_id(row),
        product=_ref(row.get("product_id")),
        lot=_ref(row.get("lot_id")),
        lot_name=_str_or_none(row.get("lot_name")),
        quantity=_float_or_zero(row.get("quantity")),
        picked=_bool_or_false(row.get("picked")),
        location=_ref(row.get("location_id")),
        location_dest=_ref(row.get("location_dest_id")),
    )


@dataclass
class _TransferProductInfo:
    """Parsed ``product.product`` data needed to plan transfer lines."""

    product_id: int
    name: str
    tracking: str
    uom_id: int | None


@dataclass
class _TransferLinePlan:
    """Validated transfer line with its resolved lot reference."""

    product_id: int
    product_name: str
    tracking: str
    uom_id: int | None
    quantity: float
    lot_id: int | None
    lot_name: str | None
    lot_display_name: str | None


@dataclass
class _AvailableBucket:
    """Available quantity for one product and lot at one location."""

    location_id: int
    quantity: float


class InventoryService:
    """Inventory business logic backed only by the Odoo client protocol."""

    def __init__(self, client: OdooClient) -> None:
        """Create the service with an Odoo client.

        Args:
            client: Client used for every Odoo call.
        """
        self._client = client
        self._fields_cache: dict[str, dict[str, dict[str, Any]]] = {}

    async def _fields_get(self, model: str) -> dict[str, dict[str, Any]]:
        """Fetch and cache ``fields_get`` metadata for a model.

        Args:
            model: Odoo model name.

        Returns:
            Mapping of field names to their metadata dicts.
        """
        cached = self._fields_cache.get(model)
        if cached is not None:
            return cached
        result = await self._client.call(
            model,
            "fields_get",
            attributes=list(_FIELDS_GET_ATTRIBUTES),
        )
        metadata: dict[str, dict[str, Any]] = {}
        if isinstance(result, dict):
            for field_name, field_meta in result.items():
                if isinstance(field_meta, dict):
                    metadata[str(field_name)] = field_meta
                else:
                    metadata[str(field_name)] = {}
        self._fields_cache[model] = metadata
        return metadata

    async def _validate_extra_fields(
        self,
        model: str,
        extra_fields: Sequence[str] | None,
    ) -> list[str]:
        """Validate and dedupe requested extra fields against metadata.

        Args:
            model: Odoo model name.
            extra_fields: Requested extra field names, or ``None``.

        Returns:
            Deduped extra field names in request order.

        Raises:
            OperationError: When a field does not exist on the model.
        """
        if not extra_fields:
            return []
        metadata = await self._fields_get(model)
        validated: list[str] = []
        seen: set[str] = set()
        for field in extra_fields:
            if field in seen:
                continue
            seen.add(field)
            if field not in metadata:
                raise OperationError(f"Unknown field '{field}' on model '{model}'")
            validated.append(field)
        return validated

    async def _present_fields(
        self,
        model: str,
        core: Sequence[str],
        extra: Sequence[str],
    ) -> list[str]:
        """Return deduped core+extra fields present in model metadata.

        Args:
            model: Odoo model name.
            core: Core field names in priority order.
            extra: Extra field names in priority order.

        Returns:
            Deduped field names that exist in the model metadata.
        """
        metadata = await self._fields_get(model)
        present: list[str] = []
        seen: set[str] = set()
        for field in [*core, *extra]:
            if field in seen:
                continue
            seen.add(field)
            if field in metadata:
                present.append(field)
        return present

    async def describe_model(
        self,
        model: str,
        *,
        query: str | None = None,
    ) -> ModelDescription:
        """Describe the fields of an allowed Odoo model.

        Args:
            model: Odoo model name to describe.
            query: Optional case-insensitive substring matched against
                field names and labels.

        Returns:
            Sorted field metadata for the model.

        Raises:
            OperationError: When the model is not in the allowlist.
        """
        if model not in ALLOWED_MODELS:
            allowed = ", ".join(sorted(ALLOWED_MODELS))
            raise OperationError(
                f"Model '{model}' is not allowed. Allowed models: {allowed}"
            )
        metadata = await self._fields_get(model)
        query_lower = query.lower() if query else None
        fields: list[ModelField] = []
        for field_name in sorted(metadata):
            meta = metadata[field_name]
            string_value = _str_or_none(meta.get("string"))
            if query_lower is not None:
                if (
                    query_lower not in field_name.lower()
                    and query_lower not in (string_value or "").lower()
                ):
                    continue
            selection: list[tuple[str, str]] | None = None
            raw_selection = meta.get("selection")
            if isinstance(raw_selection, list):
                selection = [
                    (str(item[0]), str(item[1]))
                    for item in raw_selection
                    if isinstance(item, (list, tuple)) and len(item) >= 2
                ]
            fields.append(
                ModelField(
                    name=field_name,
                    type=_str_or_none(meta.get("type")),
                    string=string_value,
                    relation=_str_or_none(meta.get("relation")),
                    readonly=_bool_or_none(meta.get("readonly")),
                    required=_bool_or_none(meta.get("required")),
                    store=_bool_or_none(meta.get("store")),
                    selection=selection,
                )
            )
        return ModelDescription(model=model, fields=fields)

    async def search_products(
        self,
        *,
        query: str | None = None,
        tracking: str | None = None,
        include_archived: bool = False,
        limit: int = 20,
        offset: int = 0,
        extra_fields: list[str] | None = None,
    ) -> Page[ProductSummary]:
        """Search products with optional filters and pagination.

        Args:
            query: Optional substring matched against name and SKU.
            tracking: Optional tracking filter (``none``/``lot``/``serial``).
            include_archived: When true, archived products are included.
            limit: Maximum number of results.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            A page of product summaries with the total count.

        Raises:
            OperationError: When an extra field does not exist.
        """
        validated_extra = await self._validate_extra_fields(
            "product.product", extra_fields
        )
        fields = await self._present_fields(
            "product.product", _PRODUCT_CORE_FIELDS, validated_extra
        )
        metadata = await self._fields_get("product.product")

        domain: list[Any] = []
        if not include_archived:
            domain.append(("active", "=", True))
        if query:
            domain.extend(
                ["|", ("name", "ilike", query), ("default_code", "ilike", query)]
            )
        if tracking:
            domain.append(("tracking", "=", tracking))

        context: dict[str, Any] | None = (
            {"active_test": False} if include_archived else None
        )
        total_result = await self._client.call(
            "product.product",
            "search_count",
            context=context,
            domain=domain,
        )
        total = (
            total_result
            if isinstance(total_result, int) and not isinstance(total_result, bool)
            else 0
        )
        rows_result = await self._client.call(
            "product.product",
            "search_read",
            context=context,
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order="name, id",
        )
        items: list[ProductSummary] = []
        if isinstance(rows_result, list):
            for row in rows_result:
                if isinstance(row, dict):
                    items.append(
                        ProductSummary(
                            **_product_kwargs(metadata, validated_extra, row),
                        )
                    )
        return Page[ProductSummary](
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_product(
        self,
        product_id: int,
        *,
        extra_fields: list[str] | None = None,
    ) -> ProductDetail:
        """Fetch one product by variant id.

        Args:
            product_id: ``product.product`` variant id.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            The detailed product record.

        Raises:
            OperationError: When an extra field does not exist.
            OdooNotFoundError: When the product does not exist.
        """
        validated_extra = await self._validate_extra_fields(
            "product.product", extra_fields
        )
        fields = await self._present_fields(
            "product.product", _PRODUCT_DETAIL_FIELDS, validated_extra
        )
        metadata = await self._fields_get("product.product")
        rows_result = await self._client.call(
            "product.product",
            "read",
            ids=[product_id],
            fields=fields,
        )
        if not isinstance(rows_result, list) or not rows_result:
            raise OdooNotFoundError(f"product.product {product_id} not found")
        row = rows_result[0]
        if not isinstance(row, dict):
            raise OdooNotFoundError(f"product.product {product_id} not found")
        return ProductDetail(
            **_product_kwargs(metadata, validated_extra, row),
            description=_str_or_none(row.get("description")),
            barcode=_str_or_none(row.get("barcode")),
            active=_bool_or_none(row.get("active")),
        )

    async def _validate_extra_values(
        self,
        model: str,
        extra_values: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Validate and normalize extra values against model metadata.

        Args:
            model: Odoo model name the fields belong to.
            extra_values: Extra field values to validate, or ``None``.

        Returns:
            Validated values ready to pass to Odoo, with ``None`` many2one
            values normalized to ``False``.

        Raises:
            OperationError: When a field is unknown, managed, readonly,
                unstored, of an unsupported type, or has an invalid value.
        """
        if not extra_values:
            return {}
        metadata = await self._fields_get(model)
        validated: dict[str, Any] = {}
        for field, value in extra_values.items():
            if field not in metadata:
                raise OperationError(f"Unknown field '{field}' on model '{model}'")
            if field in _MANAGED_EXTRA_FIELDS:
                raise OperationError(
                    f"Field '{field}' is managed and cannot be set via extra_values"
                )
            meta = metadata[field]
            if meta.get("readonly") is True or meta.get("store") is not True:
                raise OperationError(
                    f"Field '{field}' on model '{model}' is readonly or not stored"
                )
            field_type = meta.get("type")
            if field_type not in _ALLOWED_EXTRA_VALUE_TYPES:
                raise OperationError(
                    f"Field '{field}' on model '{model}' has unsupported type "
                    f"'{field_type}' for extra_values"
                )
            if field_type == "many2one":
                if value is None:
                    validated[field] = False
                    continue
                if isinstance(value, bool) or not isinstance(value, int):
                    raise OperationError(
                        f"Field '{field}' on model '{model}' expects an integer "
                        "id or None"
                    )
                validated[field] = value
                continue
            if field_type == "selection":
                allowed_keys: list[Any] = []
                raw_selection = meta.get("selection")
                if isinstance(raw_selection, list):
                    for item in raw_selection:
                        if isinstance(item, (list, tuple)) and item:
                            allowed_keys.append(item[0])
                if value not in allowed_keys:
                    raise OperationError(
                        f"Field '{field}' on model '{model}' has invalid "
                        f"selection value '{value}'"
                    )
                validated[field] = value
                continue
            validated[field] = value
        return validated

    async def _resolve_default_uom_id(self) -> int:
        """Resolve the default unit of measure id from ``ir.model.data``.

        Returns:
            The ``res_id`` of the ``uom.product_uom_unit`` external id.

        Raises:
            OperationError: When the default unit cannot be found.
        """
        rows_result = await self._client.call(
            "ir.model.data",
            "search_read",
            domain=[
                ("module", "=", "uom"),
                ("name", "=", "product_uom_unit"),
                ("model", "=", "uom.uom"),
            ],
            fields=["res_id"],
            limit=1,
        )
        if isinstance(rows_result, list) and rows_result:
            first_row = rows_result[0]
            if isinstance(first_row, dict):
                res_id = first_row.get("res_id")
                if isinstance(res_id, int) and not isinstance(res_id, bool):
                    return res_id
        raise OperationError("Default unit of measure 'uom.product_uom_unit' not found")

    async def create_product(
        self,
        *,
        name: str,
        sku: str | None = None,
        product_type: str = "consu",
        is_storable: bool = True,
        tracking: str = "none",
        list_price: float = 0.0,
        uom_id: int | None = None,
        extra_values: Mapping[str, Any] | None = None,
    ) -> ProductDetail:
        """Create a product template and return its first variant.

        Args:
            name: Product name.
            sku: Optional internal reference written as ``default_code``.
            product_type: ``"consu"`` or ``"service"``.
            is_storable: Whether the product is storable.
            tracking: ``"none"``, ``"lot"`` or ``"serial"``.
            list_price: Sales price.
            uom_id: Optional unit of measure id; the default unit is
                resolved when omitted.
            extra_values: Optional extra field values for the variant.

        Returns:
            The detailed newly created product variant.

        Raises:
            OperationError: When the type or tracking combination is
                invalid, the default unit is missing, extra values are
                invalid, or the created template has no variant.
        """
        if product_type not in {"consu", "service"}:
            raise OperationError(
                f"Invalid product_type '{product_type}'; expected 'consu' or 'service'"
            )
        if tracking not in {"none", "lot", "serial"}:
            raise OperationError(
                f"Invalid tracking '{tracking}'; expected 'none', 'lot' or 'serial'"
            )
        if product_type == "service":
            if tracking != "none":
                raise OperationError("Service products cannot use tracking")
            is_storable = False
        if tracking != "none" and not is_storable:
            raise OperationError("Tracking requires a storable product")
        resolved_uom_id = (
            uom_id if uom_id is not None else await self._resolve_default_uom_id()
        )
        extras = await self._validate_extra_values("product.product", extra_values)
        template_vals: dict[str, Any] = {
            "name": name,
            "type": product_type,
            "is_storable": is_storable,
            "tracking": tracking,
            "uom_id": resolved_uom_id,
            "list_price": list_price,
        }
        if sku is not None:
            template_vals["default_code"] = sku
        create_result = await self._client.call(
            "product.template",
            "create",
            vals_list=[template_vals],
        )
        template_id = _first_id(create_result)
        rows_result = await self._client.call(
            "product.template",
            "read",
            ids=[template_id],
            fields=["product_variant_id"],
        )
        variant_id: int | None = None
        if isinstance(rows_result, list) and rows_result:
            template_row = rows_result[0]
            if isinstance(template_row, dict):
                variant_id = _ref_id(template_row.get("product_variant_id"))
        if variant_id is None:
            raise OperationError("Created product template has no product variant")
        if extras:
            await self._client.call(
                "product.product",
                "write",
                ids=[variant_id],
                vals=extras,
            )
        return await self.get_product(
            variant_id,
            extra_fields=list(extras) if extras else None,
        )

    async def update_product(
        self,
        *,
        product_id: int,
        name: str | None = None,
        sku: str | None = None,
        list_price: float | None = None,
        description: str | None = None,
        extra_values: Mapping[str, Any] | None = None,
    ) -> ProductDetail:
        """Update a product template and/or variant fields.

        Args:
            product_id: ``product.product`` variant id.
            name: Optional new product name.
            sku: Optional new internal reference.
            list_price: Optional new sales price.
            description: Optional new description.
            extra_values: Optional extra field values for the variant.

        Returns:
            The detailed updated product variant.

        Raises:
            OperationError: When extra values are invalid or the variant
                has no template.
            OdooNotFoundError: When the product does not exist.
        """
        rows_result = await self._client.call(
            "product.product",
            "read",
            ids=[product_id],
            fields=["id", "product_tmpl_id"],
        )
        if not isinstance(rows_result, list) or not rows_result:
            raise OdooNotFoundError(f"product.product {product_id} not found")
        row = rows_result[0]
        if not isinstance(row, dict):
            raise OdooNotFoundError(f"product.product {product_id} not found")
        template_id = _ref_id(row.get("product_tmpl_id"))
        if template_id is None:
            raise OperationError(
                f"product.product {product_id} is missing its product.template"
            )
        extras = await self._validate_extra_values("product.product", extra_values)
        template_vals: dict[str, Any] = {}
        if name is not None:
            template_vals["name"] = name
        if list_price is not None:
            template_vals["list_price"] = list_price
        if description is not None:
            template_vals["description"] = description
        variant_vals: dict[str, Any] = {}
        if sku is not None:
            variant_vals["default_code"] = sku
        variant_vals.update(extras)
        if template_vals:
            await self._client.call(
                "product.template",
                "write",
                ids=[template_id],
                vals=template_vals,
            )
        if variant_vals:
            await self._client.call(
                "product.product",
                "write",
                ids=[product_id],
                vals=variant_vals,
            )
        return await self.get_product(
            product_id,
            extra_fields=list(extras) if extras else None,
        )

    async def adjust_stock(
        self,
        *,
        product_id: int,
        location_id: int,
        quantity: float,
        lot_id: int | None = None,
        lot_name: str | None = None,
        reason: str | None = None,
    ) -> StockLevel:
        """Set the inventory quantity of a product at a location.

        This is intentionally multi-call and non-atomic: it may create
        a lot, create or write a quant, apply the inventory, and read
        the quant back.

        Args:
            product_id: ``product.product`` variant id.
            location_id: ``stock.location`` id to adjust.
            quantity: Absolute inventory quantity; must be >= 0, and
                only 0 or 1 for serial-tracked products.
            lot_id: Existing ``stock.lot`` id for tracked products.
            lot_name: Lot or serial name for tracked products; an
                existing lot is reused, otherwise a new lot is created.
            reason: Audit-only reason recorded by the tool layer. The
                service accepts and ignores it; it is never sent to Odoo.

        Returns:
            The stock level read back after applying the inventory.

        Raises:
            OperationError: When the product is not storable, lot or
                quantity rules are violated, multiple or owned quants
                are found, or Odoo returns a wizard instead of applying
                the inventory.
            OdooNotFoundError: When the product, location or lot does
                not exist.
        """
        # reason is audit-only and must never be sent to Odoo.
        product_rows = await self._client.call(
            "product.product",
            "read",
            ids=[product_id],
            fields=["id", "name", "type", "is_storable", "tracking"],
        )
        if not isinstance(product_rows, list) or not product_rows:
            raise OdooNotFoundError(f"product.product {product_id} not found")
        product_row = product_rows[0]
        if not isinstance(product_row, dict):
            raise OdooNotFoundError(f"product.product {product_id} not found")
        if (
            product_row.get("type") != "consu"
            or _bool_or_none(product_row.get("is_storable")) is not True
        ):
            raise OperationError(f"Product {product_id} is not storable")

        location_rows = await self._client.call(
            "stock.location",
            "read",
            ids=[location_id],
            fields=["id", "name", "complete_name", "usage", "company_id"],
        )
        if not isinstance(location_rows, list) or not location_rows:
            raise OdooNotFoundError(f"stock.location {location_id} not found")
        location_row = location_rows[0]
        if not isinstance(location_row, dict):
            raise OdooNotFoundError(f"stock.location {location_id} not found")

        if quantity < 0:
            raise OperationError("Quantity must be >= 0")
        tracking = _str_or_none(product_row.get("tracking")) or "none"
        if tracking == "none":
            if lot_id is not None or lot_name is not None:
                raise OperationError(
                    "Untracked product does not accept lot_id or lot_name"
                )
        elif tracking in {"lot", "serial"}:
            if (lot_id is None) == (lot_name is None):
                raise OperationError(
                    "Exactly one of lot_id or lot_name is required for tracked products"
                )
            if tracking == "serial" and quantity != 0 and quantity != 1:
                raise OperationError("Serial quantity must be 0 or 1")
        else:
            raise OperationError(
                f"Unsupported tracking '{tracking}' for product {product_id}"
            )

        lot_ref: RecordRef | None = None
        if lot_id is not None:
            lot_rows = await self._client.call(
                "stock.lot",
                "read",
                ids=[lot_id],
                fields=["id", "name", "product_id"],
            )
            if not isinstance(lot_rows, list) or not lot_rows:
                raise OdooNotFoundError(f"stock.lot {lot_id} not found")
            lot_row = lot_rows[0]
            if not isinstance(lot_row, dict):
                raise OdooNotFoundError(f"stock.lot {lot_id} not found")
            if _ref_id(lot_row.get("product_id")) != product_id:
                raise OperationError(
                    f"Lot {lot_id} does not belong to product {product_id}"
                )
            lot_ref = RecordRef(
                id=_row_id(lot_row) or lot_id,
                name=str(lot_row.get("name") or ""),
            )
        elif lot_name is not None:
            stripped_name = lot_name.strip()
            if not stripped_name:
                raise OperationError("lot_name must not be empty")
            lot_rows = await self._client.call(
                "stock.lot",
                "search_read",
                domain=[("name", "=", stripped_name), ("product_id", "=", product_id)],
                fields=["id", "name", "product_id"],
                limit=1,
            )
            if isinstance(lot_rows, list) and lot_rows:
                existing_lot_row = lot_rows[0]
                if isinstance(existing_lot_row, dict):
                    lot_ref = RecordRef(
                        id=_row_id(existing_lot_row),
                        name=str(existing_lot_row.get("name") or stripped_name),
                    )
            if lot_ref is None:
                lot_vals: dict[str, Any] = {
                    "name": stripped_name,
                    "product_id": product_id,
                }
                company_id = _ref_id(location_row.get("company_id"))
                if company_id is not None:
                    lot_vals["company_id"] = company_id
                lot_create_result = await self._client.call(
                    "stock.lot",
                    "create",
                    vals_list=[lot_vals],
                )
                lot_ref = RecordRef(
                    id=_first_id(lot_create_result),
                    name=stripped_name,
                )

        quant_domain: list[Any] = [
            ("product_id", "=", product_id),
            ("location_id", "=", location_id),
            ("lot_id", "=", lot_ref.id if lot_ref is not None else False),
        ]
        quant_rows_result = await self._client.call(
            "stock.quant",
            "search_read",
            domain=quant_domain,
            fields=[
                "id",
                "product_id",
                "location_id",
                "lot_id",
                "owner_id",
                "package_id",
            ],
        )
        quant_rows: list[dict[str, Any]] = []
        if isinstance(quant_rows_result, list):
            quant_rows = [row for row in quant_rows_result if isinstance(row, dict)]
        if len(quant_rows) > 1:
            raise OperationError("Multiple quants found for product, location and lot")

        inventory_quantity = float(quantity)
        if quant_rows:
            existing_quant_row = quant_rows[0]
            if _has_reference(existing_quant_row.get("owner_id")) or _has_reference(
                existing_quant_row.get("package_id")
            ):
                raise OperationError("Quant with owner or package cannot be adjusted")
            quant_id = _row_id(existing_quant_row)
            await self._client.call(
                "stock.quant",
                "write",
                ids=[quant_id],
                vals={
                    "inventory_quantity": inventory_quantity,
                    "inventory_quantity_set": True,
                },
            )
        else:
            quant_vals: dict[str, Any] = {
                "product_id": product_id,
                "location_id": location_id,
                "inventory_quantity": inventory_quantity,
                "inventory_quantity_set": True,
            }
            if lot_ref is not None:
                quant_vals["lot_id"] = lot_ref.id
            quant_create_result = await self._client.call(
                "stock.quant",
                "create",
                vals_list=[quant_vals],
            )
            quant_id = _first_id(quant_create_result)

        apply_result = await self._client.call(
            "stock.quant",
            "action_apply_inventory",
            ids=[quant_id],
        )
        if isinstance(apply_result, dict):
            raise OperationError(
                "Odoo returned wizard "
                f"'{apply_result.get('res_model')}' instead of applying "
                "the inventory"
            )

        quant_rows_read = await self._client.call(
            "stock.quant",
            "read",
            ids=[quant_id],
            fields=[
                "id",
                "product_id",
                "location_id",
                "lot_id",
                "quantity",
                "reserved_quantity",
                "available_quantity",
            ],
        )
        if not isinstance(quant_rows_read, list) or not quant_rows_read:
            raise OdooNotFoundError(f"stock.quant {quant_id} not found")
        quant_read_row = quant_rows_read[0]
        if not isinstance(quant_read_row, dict):
            raise OdooNotFoundError(f"stock.quant {quant_id} not found")

        read_quantity = _float_or_zero(quant_read_row.get("quantity"))
        read_reserved_quantity = _float_or_zero(quant_read_row.get("reserved_quantity"))
        available_quantity = _float_or_none(quant_read_row.get("available_quantity"))
        return StockLevel(
            product=_ref(quant_read_row.get("product_id"))
            or RecordRef(
                id=product_id,
                name=str(product_row.get("name") or ""),
            ),
            location=_ref(quant_read_row.get("location_id"))
            or RecordRef(
                id=location_id,
                name=str(
                    location_row.get("complete_name") or location_row.get("name") or ""
                ),
            ),
            lot=_ref(quant_read_row.get("lot_id")) or lot_ref,
            quantity=read_quantity,
            reserved_quantity=read_reserved_quantity,
            available_quantity=(
                available_quantity
                if available_quantity is not None
                else read_quantity - read_reserved_quantity
            ),
        )

    async def create_transfer(
        self,
        *,
        transfer_type: str,
        warehouse_id: int,
        lines: Sequence[TransferLineInput],
        source_location_id: int | None = None,
        destination_location_id: int | None = None,
        origin: str | None = None,
        note: str | None = None,
    ) -> TransferDetail:
        """Create a transfer, allocating tracked lines to real locations.

        Untracked products keep the move lines Odoo creates automatically.
        Tracked outgoing and internal lines are allocated against actual
        quants in the source location subtree, and each allocation becomes
        an explicit move line at the child location that holds the stock.
        Tracked incoming lines get explicit move lines too: a new lot name
        is passed as ``lot_name`` so Odoo creates the lot on validation.

        Args:
            transfer_type: ``"incoming"``, ``"outgoing"`` or ``"internal"``.
            warehouse_id: ``stock.warehouse`` id supplying the picking type.
            lines: Transfer lines; quantities of repeated untracked
                products are summed into one move per product.
            source_location_id: Explicit source location overriding the
                picking type default.
            destination_location_id: Explicit destination location
                overriding the picking type default.
            origin: Optional origin reference written on the picking.
            note: Optional internal note written on the picking.

        Returns:
            The detailed newly created transfer.

        Raises:
            OperationError: When the transfer type, locations, products or
                lot references are invalid, a tracked line is duplicated,
                or the available quantity under the source location is
                insufficient.
            OdooNotFoundError: When the warehouse, a location, a product
                or a lot does not exist.
        """
        if transfer_type not in {"incoming", "outgoing", "internal"}:
            raise OperationError(
                f"Invalid transfer_type '{transfer_type}'; expected "
                "'incoming', 'outgoing' or 'internal'"
            )
        if not lines:
            raise OperationError("At least one transfer line is required")

        warehouse_rows = await self._client.call(
            "stock.warehouse",
            "read",
            ids=[warehouse_id],
            fields=[
                "id",
                "name",
                "code",
                "lot_stock_id",
                "in_type_id",
                "out_type_id",
                "int_type_id",
                "company_id",
            ],
        )
        if not isinstance(warehouse_rows, list) or not warehouse_rows:
            raise OdooNotFoundError(f"stock.warehouse {warehouse_id} not found")
        warehouse_row = warehouse_rows[0]
        if not isinstance(warehouse_row, dict):
            raise OdooNotFoundError(f"stock.warehouse {warehouse_id} not found")
        company_id = _ref_id(warehouse_row.get("company_id"))

        picking_type_field = {
            "incoming": "in_type_id",
            "outgoing": "out_type_id",
            "internal": "int_type_id",
        }[transfer_type]
        picking_type_id = _ref_id(warehouse_row.get(picking_type_field))
        if picking_type_id is None:
            raise OperationError(
                f"Warehouse {warehouse_id} has no picking type for "
                f"transfer type '{transfer_type}'"
            )
        picking_type_rows = await self._client.call(
            "stock.picking.type",
            "read",
            ids=[picking_type_id],
            fields=[
                "id",
                "name",
                "code",
                "default_location_src_id",
                "default_location_dest_id",
            ],
        )
        if not isinstance(picking_type_rows, list) or not picking_type_rows:
            raise OdooNotFoundError(f"stock.picking.type {picking_type_id} not found")
        picking_type_row = picking_type_rows[0]
        if not isinstance(picking_type_row, dict):
            raise OdooNotFoundError(f"stock.picking.type {picking_type_id} not found")

        source_id = (
            source_location_id
            if source_location_id is not None
            else _ref_id(picking_type_row.get("default_location_src_id"))
        )
        destination_id = (
            destination_location_id
            if destination_location_id is not None
            else _ref_id(picking_type_row.get("default_location_dest_id"))
        )
        if source_id is None:
            raise OperationError("Source location could not be resolved")
        if destination_id is None:
            raise OperationError("Destination location could not be resolved")
        if source_id == destination_id:
            raise OperationError("Source and destination locations must differ")

        location_rows = await self._client.call(
            "stock.location",
            "read",
            ids=sorted({source_id, destination_id}),
            fields=["id", "name", "complete_name", "usage", "company_id"],
        )
        found_location_ids: set[int] = set()
        if isinstance(location_rows, list):
            for location_row in location_rows:
                if isinstance(location_row, dict):
                    found_location_ids.add(_row_id(location_row))
        for required_location_id in sorted({source_id, destination_id}):
            if required_location_id not in found_location_ids:
                raise OdooNotFoundError(
                    f"stock.location {required_location_id} not found"
                )

        product_ids = sorted({line.product_id for line in lines})
        product_rows = await self._client.call(
            "product.product",
            "read",
            ids=product_ids,
            fields=[
                "id",
                "name",
                "type",
                "is_storable",
                "tracking",
                "active",
                "uom_id",
            ],
        )
        product_rows_by_id: dict[int, Mapping[str, Any]] = {}
        if isinstance(product_rows, list):
            for product_row in product_rows:
                if isinstance(product_row, dict):
                    product_rows_by_id[_row_id(product_row)] = product_row
        products: dict[int, _TransferProductInfo] = {}
        for product_id in product_ids:
            product_row = product_rows_by_id.get(product_id)
            if product_row is None:
                raise OdooNotFoundError(f"product.product {product_id} not found")
            for required_field in (
                "id",
                "name",
                "type",
                "is_storable",
                "tracking",
                "active",
                "uom_id",
            ):
                if required_field not in product_row:
                    raise OperationError(
                        f"Product {product_id} is missing required field "
                        f"'{required_field}'"
                    )
            product_name = str(product_row.get("name") or "")
            if _bool_or_none(product_row.get("active")) is False:
                raise OperationError(
                    f"Product {product_id} ({product_name}) is archived"
                )
            if (
                product_row.get("type") != "consu"
                or _bool_or_none(product_row.get("is_storable")) is not True
            ):
                raise OperationError(
                    f"Product {product_id} ({product_name}) is not storable"
                )
            tracking_value = _str_or_none(product_row.get("tracking")) or "none"
            product_uom_id = _ref_id(product_row.get("uom_id"))
            if tracking_value in {"lot", "serial"} and product_uom_id is None:
                raise OperationError(
                    f"Product {product_id} ({product_name}) is missing its "
                    "unit of measure"
                )
            products[product_id] = _TransferProductInfo(
                product_id=product_id,
                name=product_name,
                tracking=tracking_value,
                uom_id=product_uom_id,
            )

        plans: list[_TransferLinePlan] = []
        seen_tracked_keys: set[tuple[int, tuple[str, int | str]]] = set()
        for line in lines:
            product = products[line.product_id]
            quantity = float(line.quantity)
            if quantity <= 0:
                raise OperationError("Quantity must be > 0")
            tracking = product.tracking
            resolved_lot_id: int | None = None
            pending_lot_name: str | None = None
            lot_display_name: str | None = None
            if tracking == "none":
                if line.lot_id is not None or line.lot_name is not None:
                    raise OperationError(
                        f"Product {product.product_id} ({product.name}) is "
                        "untracked and does not accept lot_id or lot_name"
                    )
            elif tracking in {"lot", "serial"}:
                if (line.lot_id is None) == (line.lot_name is None):
                    raise OperationError(
                        "Exactly one of lot_id or lot_name is required "
                        "for tracked products"
                    )
                if tracking == "serial" and quantity != 1.0:
                    raise OperationError("Serial quantity must be 1 per transfer line")
                if line.lot_id is not None:
                    lot_rows = await self._client.call(
                        "stock.lot",
                        "read",
                        ids=[line.lot_id],
                        fields=["id", "name", "product_id"],
                    )
                    if not isinstance(lot_rows, list) or not lot_rows:
                        raise OdooNotFoundError(f"stock.lot {line.lot_id} not found")
                    lot_row = lot_rows[0]
                    if not isinstance(lot_row, dict):
                        raise OdooNotFoundError(f"stock.lot {line.lot_id} not found")
                    if _ref_id(lot_row.get("product_id")) != line.product_id:
                        raise OperationError(
                            f"Lot {line.lot_id} does not belong to product "
                            f"{line.product_id}"
                        )
                    resolved_lot_id = _row_id(lot_row) or line.lot_id
                    lot_display_name = str(lot_row.get("name") or "")
                elif line.lot_name is not None:
                    stripped_name = line.lot_name.strip()
                    if not stripped_name:
                        raise OperationError("lot_name must not be empty")
                    lot_rows = await self._client.call(
                        "stock.lot",
                        "search_read",
                        domain=[
                            ("name", "=", stripped_name),
                            ("product_id", "=", line.product_id),
                        ],
                        fields=["id", "name", "product_id"],
                        limit=1,
                    )
                    existing_lot_id: int | None = None
                    existing_lot_name = stripped_name
                    if isinstance(lot_rows, list) and lot_rows:
                        existing_lot_row = lot_rows[0]
                        if isinstance(existing_lot_row, dict):
                            existing_lot_id = _row_id(existing_lot_row) or None
                            existing_lot_name = str(
                                existing_lot_row.get("name") or stripped_name
                            )
                    if existing_lot_id is not None:
                        resolved_lot_id = existing_lot_id
                        lot_display_name = existing_lot_name
                    elif transfer_type == "incoming":
                        pending_lot_name = stripped_name
                        lot_display_name = stripped_name
                    else:
                        raise OperationError(
                            f"Lot '{stripped_name}' not found for product "
                            f"{line.product_id} ({product.name})"
                        )
            else:
                raise OperationError(
                    f"Unsupported tracking '{tracking}' for product "
                    f"{product.product_id}"
                )
            if tracking in {"lot", "serial"}:
                lot_key: tuple[str, int | str] = (
                    ("id", resolved_lot_id)
                    if resolved_lot_id is not None
                    else ("name", pending_lot_name or "")
                )
                duplicate_key = (line.product_id, lot_key)
                if duplicate_key in seen_tracked_keys:
                    raise OperationError(
                        f"Duplicate line for product {line.product_id} "
                        f"with lot {lot_display_name or lot_key[1]}"
                    )
                seen_tracked_keys.add(duplicate_key)
            plans.append(
                _TransferLinePlan(
                    product_id=product.product_id,
                    product_name=product.name,
                    tracking=tracking,
                    uom_id=product.uom_id,
                    quantity=quantity,
                    lot_id=resolved_lot_id,
                    lot_name=pending_lot_name,
                    lot_display_name=lot_display_name,
                )
            )

        tracked_plans = [plan for plan in plans if plan.tracking in {"lot", "serial"}]
        allocation_specs: list[tuple[_TransferLinePlan, int, float]] = []
        if transfer_type in {"outgoing", "internal"}:
            required_by_pair: dict[tuple[int, int], float] = {}
            first_plan_by_pair: dict[tuple[int, int], _TransferLinePlan] = {}
            for plan in tracked_plans:
                if plan.lot_id is None:
                    raise OperationError(
                        f"Product {plan.product_id} ({plan.product_name}) "
                        "line is missing its lot"
                    )
                pair = (plan.product_id, plan.lot_id)
                required_by_pair[pair] = required_by_pair.get(pair, 0.0) + plan.quantity
                first_plan_by_pair.setdefault(pair, plan)
            buckets_by_pair: dict[tuple[int, int], list[_AvailableBucket]] = {}
            for pair, required_quantity in required_by_pair.items():
                quant_product_id, quant_lot_id = pair
                quant_rows = await self._client.call(
                    "stock.quant",
                    "search_read",
                    domain=[
                        ("product_id", "=", quant_product_id),
                        ("lot_id", "=", quant_lot_id),
                        ("location_id", "child_of", source_id),
                    ],
                    fields=["location_id", "quantity", "reserved_quantity"],
                )
                available_by_location: dict[int, float] = {}
                if isinstance(quant_rows, list):
                    for quant_row in quant_rows:
                        if not isinstance(quant_row, dict):
                            continue
                        quant_location_id = _ref_id(quant_row.get("location_id"))
                        if quant_location_id is None:
                            continue
                        available = _float_or_zero(
                            quant_row.get("quantity")
                        ) - _float_or_zero(quant_row.get("reserved_quantity"))
                        available_by_location[quant_location_id] = (
                            available_by_location.get(quant_location_id, 0.0)
                            + available
                        )
                buckets = [
                    _AvailableBucket(
                        location_id=bucket_location_id,
                        quantity=bucket_quantity,
                    )
                    for bucket_location_id, bucket_quantity in sorted(
                        available_by_location.items()
                    )
                    if bucket_quantity > 0
                ]
                total_available = sum(bucket.quantity for bucket in buckets)
                if total_available < required_quantity:
                    pair_plan = first_plan_by_pair[pair]
                    lot_label = pair_plan.lot_display_name or str(quant_lot_id)
                    raise OperationError(
                        f"Insufficient available quantity for product "
                        f"{quant_product_id} ({pair_plan.product_name}), "
                        f"lot {quant_lot_id} ({lot_label}): required "
                        f"{required_quantity:g}, available "
                        f"{total_available:g}"
                    )
                buckets_by_pair[pair] = buckets
            for plan in tracked_plans:
                plan_lot_id = plan.lot_id
                if plan_lot_id is None:
                    raise OperationError(
                        f"Product {plan.product_id} ({plan.product_name}) "
                        "line is missing its lot"
                    )
                remaining = plan.quantity
                for bucket in buckets_by_pair[(plan.product_id, plan_lot_id)]:
                    if remaining <= 0:
                        break
                    if bucket.quantity <= 0:
                        continue
                    taken = min(bucket.quantity, remaining)
                    allocation_specs.append((plan, bucket.location_id, float(taken)))
                    bucket.quantity -= taken
                    remaining -= taken
        else:
            for plan in tracked_plans:
                allocation_specs.append((plan, source_id, plan.quantity))

        totals_by_product: dict[int, float] = {}
        product_order: list[int] = []
        for plan in plans:
            if plan.product_id not in totals_by_product:
                product_order.append(plan.product_id)
            totals_by_product[plan.product_id] = (
                totals_by_product.get(plan.product_id, 0.0) + plan.quantity
            )
        move_vals = [
            (
                0,
                0,
                {
                    "product_id": ordered_product_id,
                    "product_uom_qty": float(totals_by_product[ordered_product_id]),
                    "location_id": source_id,
                    "location_dest_id": destination_id,
                },
            )
            for ordered_product_id in product_order
        ]
        picking_vals: dict[str, Any] = {
            "picking_type_id": picking_type_id,
            "location_id": source_id,
            "location_dest_id": destination_id,
            "origin": origin or False,
            "note": note or False,
            "move_ids": move_vals,
        }
        create_result = await self._client.call(
            "stock.picking",
            "create",
            vals_list=[picking_vals],
        )
        picking_id = _first_id(create_result)
        await self._client.call(
            "stock.picking",
            "action_confirm",
            ids=[picking_id],
        )
        state_rows = await self._client.call(
            "stock.picking",
            "read",
            ids=[picking_id],
            fields=["state"],
        )
        state: str | None = None
        if (
            isinstance(state_rows, list)
            and state_rows
            and isinstance(state_rows[0], dict)
        ):
            state = _str_or_none(state_rows[0].get("state"))
        if state == "confirmed":
            await self._client.call(
                "stock.picking",
                "action_assign",
                ids=[picking_id],
            )

        if tracked_plans:
            tracked_product_ids = list(
                dict.fromkeys(
                    plan.product_id
                    for plan in plans
                    if plan.tracking in {"lot", "serial"}
                )
            )
            move_rows = await self._client.call(
                "stock.move",
                "search_read",
                domain=[
                    ("picking_id", "=", picking_id),
                    ("product_id", "in", tracked_product_ids),
                ],
                fields=["id", "product_id"],
                order="id",
            )
            move_id_by_product: dict[int, int] = {}
            if isinstance(move_rows, list):
                for move_row in move_rows:
                    if not isinstance(move_row, dict):
                        continue
                    move_product_id = _ref_id(move_row.get("product_id"))
                    move_id = _row_id(move_row)
                    if move_product_id is not None and move_id:
                        move_id_by_product[move_product_id] = move_id
            move_ids: list[int] = []
            for tracked_product_id in tracked_product_ids:
                resolved_move_id = move_id_by_product.get(tracked_product_id)
                if resolved_move_id is None:
                    raise OperationError(
                        f"No move found for product {tracked_product_id} "
                        f"on picking {picking_id}"
                    )
                move_ids.append(resolved_move_id)

            auto_line_rows = await self._client.call(
                "stock.move.line",
                "search_read",
                domain=[("move_id", "in", move_ids)],
                fields=["id"],
            )
            auto_line_ids: list[int] = []
            if isinstance(auto_line_rows, list):
                for auto_line_row in auto_line_rows:
                    if isinstance(auto_line_row, dict):
                        auto_line_id = _row_id(auto_line_row)
                        if auto_line_id:
                            auto_line_ids.append(auto_line_id)
            if auto_line_ids:
                await self._client.call(
                    "stock.move.line",
                    "unlink",
                    ids=auto_line_ids,
                )

            move_line_vals_list: list[dict[str, Any]] = []
            for plan, allocated_location_id, allocated_quantity in allocation_specs:
                line_vals: dict[str, Any] = {
                    "move_id": move_id_by_product[plan.product_id],
                    "picking_id": picking_id,
                    "product_id": plan.product_id,
                    "product_uom_id": plan.uom_id,
                    "quantity": float(allocated_quantity),
                }
                if plan.lot_name is not None:
                    line_vals["lot_name"] = plan.lot_name
                elif plan.lot_id is not None:
                    line_vals["lot_id"] = plan.lot_id
                else:
                    raise OperationError(
                        f"Product {plan.product_id} ({plan.product_name}) "
                        "line is missing its lot"
                    )
                line_vals["location_id"] = allocated_location_id
                line_vals["location_dest_id"] = destination_id
                if company_id is not None:
                    line_vals["company_id"] = company_id
                move_line_vals_list.append(line_vals)
            if move_line_vals_list:
                await self._client.call(
                    "stock.move.line",
                    "create",
                    vals_list=move_line_vals_list,
                )

        return await self.get_transfer(picking_id)

    async def validate_transfer(self, picking_id: int) -> TransferDetail:
        """Validate an assigned transfer and return its final state.

        Args:
            picking_id: ``stock.picking`` id to validate.

        Returns:
            The detailed transfer read back after validation.

        Raises:
            OperationError: When the transfer is not assigned, has no
                moves, a move quantity differs from its demand, a tracked
                move line is missing its lot or serial, Odoo returns a
                wizard, or the transfer is not done afterwards.
            OdooNotFoundError: When the transfer does not exist.
        """
        picking_rows = await self._client.call(
            "stock.picking",
            "read",
            ids=[picking_id],
            fields=["id", "name", "state"],
        )
        if not isinstance(picking_rows, list) or not picking_rows:
            raise OdooNotFoundError(f"stock.picking {picking_id} not found")
        picking_row = picking_rows[0]
        if not isinstance(picking_row, dict):
            raise OdooNotFoundError(f"stock.picking {picking_id} not found")
        state = _str_or_none(picking_row.get("state"))
        if state != "assigned":
            raise OperationError(
                f"Transfer {picking_id} is in state '{state}'; only assigned "
                "transfers can be validated"
            )

        move_rows_result = await self._client.call(
            "stock.move",
            "search_read",
            domain=[("picking_id", "=", picking_id)],
            fields=["id", "product_id", "product_uom_qty", "quantity"],
            order="id",
        )
        move_rows: list[dict[str, Any]] = []
        if isinstance(move_rows_result, list):
            move_rows = [row for row in move_rows_result if isinstance(row, dict)]
        if not move_rows:
            raise OperationError(f"Transfer {picking_id} has no moves to validate")

        product_id_set: set[int] = set()
        for move_row in move_rows:
            move_product_id = _ref_id(move_row.get("product_id"))
            if move_product_id is not None:
                product_id_set.add(move_product_id)
        product_ids = sorted(product_id_set)
        tracking_by_product: dict[int, str] = {}
        name_by_product: dict[int, str] = {}
        if product_ids:
            product_rows_result = await self._client.call(
                "product.product",
                "read",
                ids=product_ids,
                fields=["id", "name", "tracking"],
            )
            if isinstance(product_rows_result, list):
                for product_row in product_rows_result:
                    if isinstance(product_row, dict):
                        product_row_id = _row_id(product_row)
                        tracking_by_product[product_row_id] = (
                            _str_or_none(product_row.get("tracking")) or "none"
                        )
                        name_by_product[product_row_id] = str(
                            product_row.get("name") or ""
                        )

        for move_row in move_rows:
            move_product_ref = _ref(move_row.get("product_id"))
            if move_product_ref is not None:
                move_product_id = move_product_ref.id
            else:
                move_product_id = _ref_id(move_row.get("product_id")) or 0
            product_name = name_by_product.get(move_product_id) or (
                move_product_ref.name if move_product_ref is not None else ""
            )
            demand = _float_or_zero(move_row.get("product_uom_qty"))
            actual = _float_or_zero(move_row.get("quantity"))
            if demand <= 0 or abs(actual - demand) > 1e-6:
                raise OperationError(
                    f"Transfer {picking_id} quantity mismatch for product "
                    f"{move_product_id} ({product_name}): demand {demand:g}, "
                    f"actual {actual:g}; check stock and lots before validating"
                )

        line_rows_result = await self._client.call(
            "stock.move.line",
            "search_read",
            domain=[("picking_id", "=", picking_id)],
            fields=["id", "product_id", "lot_id", "lot_name", "quantity"],
            order="id",
        )
        if isinstance(line_rows_result, list):
            for line_row in line_rows_result:
                if not isinstance(line_row, dict):
                    continue
                if _float_or_zero(line_row.get("quantity")) <= 0:
                    continue
                line_product_ref = _ref(line_row.get("product_id"))
                if line_product_ref is not None:
                    line_product_id = line_product_ref.id
                else:
                    line_product_id = _ref_id(line_row.get("product_id")) or 0
                if tracking_by_product.get(line_product_id, "none") == "none":
                    continue
                lot_name = _str_or_none(line_row.get("lot_name"))
                if _has_reference(line_row.get("lot_id")) or (
                    lot_name is not None and lot_name.strip()
                ):
                    continue
                product_name = name_by_product.get(line_product_id) or (
                    line_product_ref.name if line_product_ref is not None else ""
                )
                raise OperationError(
                    f"Tracked product {line_product_id} ({product_name}) move "
                    "line is missing its lot/serial; set a lot or serial "
                    "before validating"
                )

        validate_result = await self._client.call(
            "stock.picking",
            "button_validate",
            ids=[picking_id],
        )
        if isinstance(validate_result, dict):
            raise OperationError(
                "Odoo returned wizard "
                f"'{validate_result.get('res_model')}' instead of validating "
                f"transfer {picking_id}"
            )

        final_rows = await self._client.call(
            "stock.picking",
            "read",
            ids=[picking_id],
            fields=["state"],
        )
        final_state: str | None = None
        if (
            isinstance(final_rows, list)
            and final_rows
            and isinstance(final_rows[0], dict)
        ):
            final_state = _str_or_none(final_rows[0].get("state"))
        if final_state != "done":
            raise OperationError(
                f"Transfer {picking_id} did not complete validation "
                f"(state: {final_state})"
            )
        return await self.get_transfer(picking_id)

    async def search_lots(
        self,
        *,
        product_id: int | None = None,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
        extra_fields: list[str] | None = None,
    ) -> Page[LotSummary]:
        """Search lots with optional product and text filters.

        Args:
            product_id: Optional ``product.product`` variant id filter.
            query: Optional substring matched against lot name and ref.
            limit: Maximum number of results.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            A page of lot summaries with the total count.

        Raises:
            OperationError: When an extra field does not exist.
        """
        validated_extra = await self._validate_extra_fields("stock.lot", extra_fields)
        fields = await self._present_fields(
            "stock.lot", _LOT_CORE_FIELDS, validated_extra
        )
        metadata = await self._fields_get("stock.lot")

        domain: list[Any] = []
        if product_id is not None:
            domain.append(("product_id", "=", product_id))
        if query:
            domain.extend(["|", ("name", "ilike", query), ("ref", "ilike", query)])

        total_result = await self._client.call(
            "stock.lot",
            "search_count",
            domain=domain,
        )
        total = (
            total_result
            if isinstance(total_result, int) and not isinstance(total_result, bool)
            else 0
        )
        rows_result = await self._client.call(
            "stock.lot",
            "search_read",
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order="name, id",
        )
        items: list[LotSummary] = []
        if isinstance(rows_result, list):
            for row in rows_result:
                if isinstance(row, dict):
                    row_id = row.get("id")
                    items.append(
                        LotSummary(
                            id=(
                                row_id
                                if isinstance(row_id, int)
                                and not isinstance(row_id, bool)
                                else 0
                            ),
                            name=str(row.get("name") or ""),
                            product=_ref(row.get("product_id")),
                            product_qty=_float_or_none(row.get("product_qty")),
                            ref=_str_or_none(row.get("ref")),
                            extra=_extra_dict(metadata, validated_extra, row),
                        )
                    )
        return Page[LotSummary](
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_stock_levels(
        self,
        *,
        product_id: int | None = None,
        warehouse_id: int | None = None,
        location_id: int | None = None,
        lot_id: int | None = None,
        include_zero: bool = False,
        limit: int = 20,
        offset: int = 0,
        extra_fields: list[str] | None = None,
    ) -> Page[StockLevel]:
        """Fetch aggregated stock levels grouped by product, location and lot.

        Args:
            product_id: Optional ``product.product`` variant id filter.
            warehouse_id: Optional ``stock.warehouse`` id filter.
            location_id: Optional ``stock.location`` id filter.
            lot_id: Optional ``stock.lot`` id filter.
            include_zero: When true, groups with zero quantity are included.
            limit: Maximum number of groups to return.
            offset: Number of groups to skip.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            A page of aggregated stock levels with the group total.

        Raises:
            OperationError: When an extra field does not exist.
            OdooNotFoundError: When the warehouse does not exist.
        """
        validated_extra = await self._validate_extra_fields("stock.quant", extra_fields)
        fields = await self._present_fields(
            "stock.quant", _QUANT_CORE_FIELDS, validated_extra
        )
        metadata = await self._fields_get("stock.quant")

        domain: list[Any] = []
        if product_id is not None:
            domain.append(("product_id", "=", product_id))
        if lot_id is not None:
            domain.append(("lot_id", "=", lot_id))
        if location_id is not None:
            domain.append(("location_id", "child_of", location_id))
        if warehouse_id is not None:
            warehouse_rows = await self._client.call(
                "stock.warehouse",
                "read",
                ids=[warehouse_id],
                fields=["id", "lot_stock_id"],
            )
            if not isinstance(warehouse_rows, list) or not warehouse_rows:
                raise OdooNotFoundError(f"stock.warehouse {warehouse_id} not found")
            warehouse_row = warehouse_rows[0]
            if not isinstance(warehouse_row, dict):
                raise OdooNotFoundError(f"stock.warehouse {warehouse_id} not found")
            stock_location_id = _ref_id(warehouse_row.get("lot_stock_id"))
            if stock_location_id is None:
                raise OperationError(
                    f"Warehouse {warehouse_id} has no stock location (lot_stock_id)"
                )
            domain.append(("location_id", "child_of", stock_location_id))
        if location_id is None:
            domain.append(("location_id.usage", "=", "internal"))

        rows_result = await self._client.call(
            "stock.quant",
            "search_read",
            domain=domain,
            fields=fields,
            order="id",
        )

        groups: dict[tuple[int, int, int], dict[str, Any]] = {}
        if isinstance(rows_result, list):
            for row in rows_result:
                if not isinstance(row, dict):
                    continue
                product_ref = _ref(row.get("product_id"))
                location_ref = _ref(row.get("location_id"))
                lot_ref = _ref(row.get("lot_id"))
                product_key = (
                    product_ref.id
                    if product_ref is not None
                    else (_ref_id(row.get("product_id")) or 0)
                )
                location_key = (
                    location_ref.id
                    if location_ref is not None
                    else (_ref_id(row.get("location_id")) or 0)
                )
                lot_key = _ref_id(row.get("lot_id")) or 0
                key = (product_key, location_key, lot_key)
                quantity = _float_or_zero(row.get("quantity"))
                reserved_quantity = _float_or_zero(row.get("reserved_quantity"))
                existing = groups.get(key)
                if existing is None:
                    groups[key] = {
                        "product": product_ref,
                        "location": location_ref,
                        "lot": lot_ref,
                        "quantity": quantity,
                        "reserved_quantity": reserved_quantity,
                        "first_row": row,
                    }
                else:
                    existing["quantity"] = float(existing["quantity"]) + quantity
                    existing["reserved_quantity"] = (
                        float(existing["reserved_quantity"]) + reserved_quantity
                    )

        levels: list[StockLevel] = []
        for (product_key, location_key, _lot_key), group in groups.items():
            quantity = float(group["quantity"])
            reserved_quantity = float(group["reserved_quantity"])
            if not include_zero and quantity == 0 and reserved_quantity == 0:
                continue
            product = group["product"]
            if product is None:
                product = RecordRef(id=product_key, name="")
            location = group["location"]
            if location is None:
                location = RecordRef(id=location_key, name="")
            levels.append(
                StockLevel(
                    product=product,
                    location=location,
                    lot=group["lot"],
                    quantity=quantity,
                    reserved_quantity=reserved_quantity,
                    available_quantity=quantity - reserved_quantity,
                    extra=_extra_dict(metadata, validated_extra, group["first_row"]),
                )
            )
        levels.sort(
            key=lambda item: (
                item.product.id,
                item.location.id,
                item.lot.id if item.lot else 0,
            )
        )
        total = len(levels)
        paged_items = levels[offset : offset + limit]
        return Page[StockLevel](
            items=paged_items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def list_warehouses(self) -> list[Warehouse]:
        """List all warehouses.

        Returns:
            Warehouse summaries ordered by id.
        """
        fields = await self._present_fields("stock.warehouse", _WAREHOUSE_FIELDS, [])
        rows_result = await self._client.call(
            "stock.warehouse",
            "search_read",
            fields=fields,
            order="id",
        )
        warehouses: list[Warehouse] = []
        if isinstance(rows_result, list):
            for row in rows_result:
                if isinstance(row, dict):
                    warehouses.append(
                        Warehouse(
                            id=_row_id(row),
                            name=str(row.get("name") or ""),
                            code=_str_or_none(row.get("code")),
                            stock_location=_ref(row.get("lot_stock_id")),
                        )
                    )
        return warehouses

    async def search_locations(
        self,
        *,
        warehouse_id: int | None = None,
        usage: str | None = None,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
        extra_fields: list[str] | None = None,
    ) -> Page[Location]:
        """Search locations with optional filters and pagination.

        Args:
            warehouse_id: Optional ``stock.warehouse`` id filter.
            usage: Optional location usage filter.
            query: Optional substring matched against name and complete name.
            limit: Maximum number of results.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            A page of location summaries with the total count.

        Raises:
            OperationError: When an extra field does not exist.
        """
        validated_extra = await self._validate_extra_fields(
            "stock.location", extra_fields
        )
        fields = await self._present_fields(
            "stock.location", _LOCATION_CORE_FIELDS, validated_extra
        )
        metadata = await self._fields_get("stock.location")

        domain: list[Any] = []
        if warehouse_id is not None:
            domain.append(("warehouse_id", "=", warehouse_id))
        if usage:
            domain.append(("usage", "=", usage))
        if query:
            domain.extend(
                [
                    "|",
                    ("name", "ilike", query),
                    ("complete_name", "ilike", query),
                ]
            )

        total_result = await self._client.call(
            "stock.location",
            "search_count",
            domain=domain,
        )
        total = (
            total_result
            if isinstance(total_result, int) and not isinstance(total_result, bool)
            else 0
        )
        rows_result = await self._client.call(
            "stock.location",
            "search_read",
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order="complete_name, id",
        )
        items: list[Location] = []
        if isinstance(rows_result, list):
            for row in rows_result:
                if isinstance(row, dict):
                    items.append(
                        Location(
                            id=_row_id(row),
                            name=str(row.get("name") or ""),
                            complete_name=_str_or_none(row.get("complete_name")),
                            usage=_str_or_none(row.get("usage")),
                            location=_ref(row.get("location_id")),
                            warehouse=_ref(row.get("warehouse_id")),
                            extra=_extra_dict(metadata, validated_extra, row),
                        )
                    )
        return Page[Location](
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def search_transfers(
        self,
        *,
        state: str | None = None,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
        extra_fields: list[str] | None = None,
    ) -> Page[TransferSummary]:
        """Search transfers with optional filters and pagination.

        Args:
            state: Optional picking state filter.
            query: Optional substring matched against name and origin.
            limit: Maximum number of results.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and return.

        Returns:
            A page of transfer summaries with the total count.

        Raises:
            OperationError: When an extra field does not exist.
        """
        validated_extra = await self._validate_extra_fields(
            "stock.picking", extra_fields
        )
        fields = await self._present_fields(
            "stock.picking", _PICKING_CORE_FIELDS, validated_extra
        )
        metadata = await self._fields_get("stock.picking")

        domain: list[Any] = []
        if state:
            domain.append(("state", "=", state))
        if query:
            domain.extend(["|", ("name", "ilike", query), ("origin", "ilike", query)])

        total_result = await self._client.call(
            "stock.picking",
            "search_count",
            domain=domain,
        )
        total = (
            total_result
            if isinstance(total_result, int) and not isinstance(total_result, bool)
            else 0
        )
        rows_result = await self._client.call(
            "stock.picking",
            "search_read",
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order="id desc",
        )
        items: list[TransferSummary] = []
        if isinstance(rows_result, list):
            for row in rows_result:
                if isinstance(row, dict):
                    items.append(
                        TransferSummary(
                            **_transfer_kwargs(metadata, validated_extra, row),
                        )
                    )
        return Page[TransferSummary](
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_transfer(self, picking_id: int) -> TransferDetail:
        """Fetch one transfer with its moves and move lines.

        Args:
            picking_id: ``stock.picking`` id.

        Returns:
            The detailed transfer record with nested moves and move lines.

        Raises:
            OdooNotFoundError: When the transfer does not exist.
        """
        picking_fields = await self._present_fields(
            "stock.picking", _PICKING_DETAIL_FIELDS, []
        )
        move_fields = await self._present_fields("stock.move", _MOVE_CORE_FIELDS, [])
        move_line_fields = await self._present_fields(
            "stock.move.line", _MOVE_LINE_CORE_FIELDS, []
        )
        picking_metadata = await self._fields_get("stock.picking")

        rows_result = await self._client.call(
            "stock.picking",
            "read",
            ids=[picking_id],
            fields=picking_fields,
        )
        if not isinstance(rows_result, list) or not rows_result:
            raise OdooNotFoundError(f"stock.picking {picking_id} not found")
        row = rows_result[0]
        if not isinstance(row, dict):
            raise OdooNotFoundError(f"stock.picking {picking_id} not found")

        moves_result = await self._client.call(
            "stock.move",
            "search_read",
            domain=[("picking_id", "=", picking_id)],
            fields=move_fields,
            order="id",
        )
        move_lines_result = await self._client.call(
            "stock.move.line",
            "search_read",
            domain=[("picking_id", "=", picking_id)],
            fields=move_line_fields,
            order="id",
        )

        moves: list[Move] = []
        if isinstance(moves_result, list):
            for move_row in moves_result:
                if isinstance(move_row, dict):
                    moves.append(_move_from_row(move_row))

        move_lines: list[MoveLine] = []
        if isinstance(move_lines_result, list):
            for line_row in move_lines_result:
                if isinstance(line_row, dict):
                    move_lines.append(_move_line_from_row(line_row))

        return TransferDetail(
            **_transfer_kwargs(picking_metadata, [], row),
            note=_str_or_none(row.get("note")),
            moves=moves,
            move_lines=move_lines,
        )
