"""Inventory service: business logic for product, lot and stock reads."""

from collections.abc import Mapping, Sequence
from typing import Any

from odoo_mcp.core.client import OdooClient
from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.core.schemas import Page, RecordRef
from odoo_mcp.domains.inventory.models import (
    LotSummary,
    ModelDescription,
    ModelField,
    ProductDetail,
    ProductSummary,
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
