"""MCP tool registration for the inventory domain."""

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from odoo_mcp.core.errors import OdooError, OperationError
from odoo_mcp.core.safety import audit_write
from odoo_mcp.core.schemas import Page
from odoo_mcp.domains.inventory.models import (
    Location,
    LotSummary,
    ModelDescription,
    ProductDetail,
    ProductSummary,
    StockLevel,
    TransferDetail,
    TransferLineInput,
    TransferSummary,
    Warehouse,
)
from odoo_mcp.runtime import AppState

_READ = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
_CREATE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
_UPDATE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
_DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


def register_tools(mcp: MCPServer, *, read_only: bool = True) -> None:
    """Register inventory tools on an MCP server.

    Args:
        mcp: MCP server receiving the tool registrations.
        read_only: When true, register only the read tools. When false,
            also register the write tools.
    """

    @mcp.tool(annotations=_READ)
    async def search_products(
        ctx: Context[AppState],
        query: Annotated[
            str | None,
            Field(description="Optional substring matched against name and SKU."),
        ] = None,
        tracking: Annotated[
            Literal["none", "lot", "serial"] | None,
            Field(description="Optional tracking filter: none, lot, or serial."),
        ] = None,
        include_archived: Annotated[
            bool,
            Field(description="When true, archived products are included."),
        ] = False,
        limit: Annotated[
            int,
            Field(description="Maximum number of results to return.", ge=1, le=100),
        ] = 20,
        offset: Annotated[
            int,
            Field(description="Number of results to skip.", ge=0),
        ] = 0,
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional product.product field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> Page[ProductSummary]:
        """Search products with optional filters and pagination.

        Returned product ids are product.product variant ids, not
        template ids. Prefer ids over names in follow-up calls.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            query: Optional substring matched against name and SKU.
            tracking: Optional tracking filter (``none``, ``lot``, or
                ``serial``).
            include_archived: When true, archived products are included.
            limit: Maximum number of results to return.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            A page of product summaries with ``items`` and ``total``.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.search_products(
                query=query,
                tracking=tracking,
                include_archived=include_archived,
                limit=limit,
                offset=offset,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def get_product(
        ctx: Context[AppState],
        product_id: Annotated[
            int,
            Field(
                description=("product.product variant id (not a template id)."),
                gt=0,
            ),
        ],
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional product.product field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> ProductDetail:
        """Fetch one product by its product.product variant id.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            product_id: product.product variant id; prefer this id over
                a product name in follow-up calls.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            The detailed product record for the variant id.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.get_product(
                product_id=product_id,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def search_lots(
        ctx: Context[AppState],
        product_id: Annotated[
            int | None,
            Field(
                description=(
                    "Optional product.product variant id filter (not a template id)."
                ),
                gt=0,
            ),
        ] = None,
        query: Annotated[
            str | None,
            Field(description="Optional substring matched against lot name and ref."),
        ] = None,
        limit: Annotated[
            int,
            Field(description="Maximum number of results to return.", ge=1, le=100),
        ] = 20,
        offset: Annotated[
            int,
            Field(description="Number of results to skip.", ge=0),
        ] = 0,
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional stock.lot field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> Page[LotSummary]:
        """Search lots with optional product and text filters.

        Prefer returned lot ids over lot names in follow-up calls.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            product_id: Optional product.product variant id filter.
            query: Optional substring matched against lot name and ref.
            limit: Maximum number of results to return.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            A page of lot summaries with ``items`` and ``total``.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.search_lots(
                product_id=product_id,
                query=query,
                limit=limit,
                offset=offset,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def get_stock_levels(
        ctx: Context[AppState],
        product_id: Annotated[
            int | None,
            Field(
                description=(
                    "Optional product.product variant id filter (not a template id)."
                ),
                gt=0,
            ),
        ] = None,
        warehouse_id: Annotated[
            int | None,
            Field(
                description="Optional stock.warehouse id filter.",
                gt=0,
            ),
        ] = None,
        location_id: Annotated[
            int | None,
            Field(
                description=(
                    "Optional stock.location id filter; stock in child "
                    "locations is included."
                ),
                gt=0,
            ),
        ] = None,
        lot_id: Annotated[
            int | None,
            Field(
                description="Optional stock.lot id filter.",
                gt=0,
            ),
        ] = None,
        include_zero: Annotated[
            bool,
            Field(description="When true, zero-quantity groups are included."),
        ] = False,
        limit: Annotated[
            int,
            Field(description="Maximum number of groups to return.", ge=1, le=100),
        ] = 20,
        offset: Annotated[
            int,
            Field(description="Number of groups to skip.", ge=0),
        ] = 0,
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional stock.quant field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> Page[StockLevel]:
        """Fetch aggregated stock levels grouped by product, location, lot.

        Prefer ids over names in filters and follow-up calls.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            product_id: Optional product.product variant id filter.
            warehouse_id: Optional stock.warehouse id filter.
            location_id: Optional stock.location id filter.
            lot_id: Optional stock.lot id filter.
            include_zero: When true, groups with zero quantity are
                included.
            limit: Maximum number of groups to return.
            offset: Number of groups to skip.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            A page of aggregated stock levels with ``items`` and
            ``total``.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.get_stock_levels(
                product_id=product_id,
                warehouse_id=warehouse_id,
                location_id=location_id,
                lot_id=lot_id,
                include_zero=include_zero,
                limit=limit,
                offset=offset,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def list_warehouses(
        ctx: Context[AppState],
    ) -> list[Warehouse]:
        """List all warehouses.

        Prefer returned warehouse ids over warehouse names or codes in
        follow-up calls.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).

        Returns:
            Warehouse summaries ordered by id, including each
            warehouse's stock location id when present.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.list_warehouses()
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def search_locations(
        ctx: Context[AppState],
        warehouse_id: Annotated[
            int | None,
            Field(
                description="Optional stock.warehouse id filter.",
                gt=0,
            ),
        ] = None,
        usage: Annotated[
            str | None,
            Field(description="Optional location usage filter."),
        ] = None,
        query: Annotated[
            str | None,
            Field(
                description=(
                    "Optional substring matched against name and complete name."
                )
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(description="Maximum number of results to return.", ge=1, le=100),
        ] = 20,
        offset: Annotated[
            int,
            Field(description="Number of results to skip.", ge=0),
        ] = 0,
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional stock.location field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> Page[Location]:
        """Search locations with optional filters and pagination.

        Prefer returned location ids over location names in follow-up
        calls.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            warehouse_id: Optional stock.warehouse id filter.
            usage: Optional location usage filter.
            query: Optional substring matched against name and complete
                name.
            limit: Maximum number of results to return.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            A page of location summaries with ``items`` and ``total``.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.search_locations(
                warehouse_id=warehouse_id,
                usage=usage,
                query=query,
                limit=limit,
                offset=offset,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def search_transfers(
        ctx: Context[AppState],
        state: Annotated[
            str | None,
            Field(description="Optional picking state filter."),
        ] = None,
        query: Annotated[
            str | None,
            Field(description="Optional substring matched against name and origin."),
        ] = None,
        limit: Annotated[
            int,
            Field(description="Maximum number of results to return.", ge=1, le=100),
        ] = 20,
        offset: Annotated[
            int,
            Field(description="Number of results to skip.", ge=0),
        ] = 0,
        extra_fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional additional stock.picking field names to "
                    "validate and return in extra."
                )
            ),
        ] = None,
    ) -> Page[TransferSummary]:
        """Search transfers with optional filters and pagination.

        Prefer returned picking ids over transfer names in follow-up
        calls, such as ``get_transfer`` and ``validate_transfer``.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            state: Optional picking state filter.
            query: Optional substring matched against name and origin.
            limit: Maximum number of results to return.
            offset: Number of results to skip.
            extra_fields: Optional additional fields to validate and
                return in ``extra``.

        Returns:
            A page of transfer summaries with ``items`` and ``total``.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.search_transfers(
                state=state,
                query=query,
                limit=limit,
                offset=offset,
                extra_fields=extra_fields,
            )
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def get_transfer(
        ctx: Context[AppState],
        picking_id: Annotated[
            int,
            Field(
                description="stock.picking id.",
                gt=0,
            ),
        ],
    ) -> TransferDetail:
        """Fetch one transfer with its moves and move lines.

        Prefer the picking id over a transfer name in follow-up calls.
        Tracked move lines show the lot or serial allocated by Odoo.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            picking_id: stock.picking id to fetch.

        Returns:
            The detailed transfer, including moves and move lines.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.get_transfer(picking_id=picking_id)
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=_READ)
    async def describe_model(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(
                description=(
                    "Odoo model name to describe; must be an allowed "
                    "inventory or product model."
                )
            ),
        ],
        query: Annotated[
            str | None,
            Field(
                description=(
                    "Optional case-insensitive substring matched "
                    "against field names and labels."
                )
            ),
        ] = None,
    ) -> ModelDescription:
        """Describe the fields of an allowed Odoo model.

        Use the returned field names first when choosing
        ``extra_fields`` or ``extra_values`` for other tools.

        Args:
            ctx: Injected MCP context (hidden; not a tool input).
            model: Odoo model name to describe.
            query: Optional case-insensitive substring matched against
                field names and labels.

        Returns:
            Sorted field metadata for the requested model.

        Raises:
            ToolError: If the inventory service raises ``OdooError`` or
                ``OperationError``.
        """
        service = ctx.request_context.lifespan_context.service
        try:
            return await service.describe_model(model=model, query=query)
        except (OdooError, OperationError) as exc:
            raise ToolError(str(exc)) from exc

    if not read_only:

        @mcp.tool(annotations=_CREATE)
        async def create_product(
            ctx: Context[AppState],
            name: Annotated[
                str,
                Field(description="Product name."),
            ],
            sku: Annotated[
                str | None,
                Field(
                    description=("Optional internal reference written as default_code.")
                ),
            ] = None,
            product_type: Annotated[
                Literal["consu", "service"],
                Field(description="Product type: consu or service."),
            ] = "consu",
            is_storable: Annotated[
                bool,
                Field(description="Whether the product is storable."),
            ] = True,
            tracking: Annotated[
                Literal["none", "lot", "serial"],
                Field(description="Tracking: none, lot, or serial."),
            ] = "none",
            list_price: Annotated[
                float,
                Field(description="Sales price."),
            ] = 0.0,
            uom_id: Annotated[
                int | None,
                Field(
                    description=(
                        "Optional uom.uom id; the default unit is "
                        "resolved when omitted."
                    ),
                    gt=0,
                ),
            ] = None,
            extra_values: Annotated[
                dict[str, Any] | None,
                Field(
                    description=(
                        "Optional extra field values for the product "
                        "variant; only existing, stored, non-readonly "
                        "scalar fields are accepted."
                    )
                ),
            ] = None,
        ) -> ProductDetail:
            """Create a product and return its first variant.

            This write tool is absent in read-only mode. Tracking
            ``lot`` or ``serial`` requires a storable product. The
            returned id is a product.product variant id; prefer ids
            over names in follow-up calls.

            Args:
                ctx: Injected MCP context (hidden; not a tool input).
                name: Product name.
                sku: Optional internal reference written as
                    ``default_code``.
                product_type: ``consu`` or ``service``.
                is_storable: Whether the product is storable.
                tracking: ``none``, ``lot``, or ``serial``.
                list_price: Sales price.
                uom_id: Optional unit of measure id.
                extra_values: Optional extra field values for the
                    variant.

            Returns:
                The detailed newly created product variant.

            Raises:
                ToolError: If the inventory service raises ``OdooError``
                    or ``OperationError``.
            """
            service = ctx.request_context.lifespan_context.service
            details: dict[str, Any] = {
                "name": name,
                "sku": sku,
                "tracking": tracking,
            }
            try:
                result = await service.create_product(
                    name=name,
                    sku=sku,
                    product_type=product_type,
                    is_storable=is_storable,
                    tracking=tracking,
                    list_price=list_price,
                    uom_id=uom_id,
                    extra_values=extra_values,
                )
            except (OdooError, OperationError) as exc:
                audit_write(
                    "create_product",
                    "product:new",
                    success=False,
                    details=details,
                    error=str(exc),
                )
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                audit_write(
                    "create_product",
                    "product:new",
                    success=False,
                    details=details,
                    error=type(exc).__name__,
                )
                raise
            audit_write(
                "create_product",
                f"product:{result.id}",
                success=True,
                details=details,
            )
            return result

        @mcp.tool(annotations=_UPDATE)
        async def update_product(
            ctx: Context[AppState],
            product_id: Annotated[
                int,
                Field(
                    description=("product.product variant id (not a template id)."),
                    gt=0,
                ),
            ],
            name: Annotated[
                str | None,
                Field(description="Optional new product name."),
            ] = None,
            sku: Annotated[
                str | None,
                Field(description="Optional new internal reference."),
            ] = None,
            list_price: Annotated[
                float | None,
                Field(description="Optional new sales price."),
            ] = None,
            description: Annotated[
                str | None,
                Field(description="Optional new description."),
            ] = None,
            extra_values: Annotated[
                dict[str, Any] | None,
                Field(
                    description=(
                        "Optional extra field values for the variant; "
                        "only existing, stored, non-readonly scalar "
                        "fields are accepted."
                    )
                ),
            ] = None,
        ) -> ProductDetail:
            """Update a product variant and return the updated record.

            This write tool is absent in read-only mode. Only supplied
            fields are changed; omit a field to leave it unchanged.
            ``product_id`` is a product.product variant id.

            Args:
                ctx: Injected MCP context (hidden; not a tool input).
                product_id: product.product variant id to update.
                name: Optional new product name.
                sku: Optional new internal reference.
                list_price: Optional new sales price.
                description: Optional new description.
                extra_values: Optional extra field values for the
                    variant.

            Returns:
                The detailed updated product variant.

            Raises:
                ToolError: If the inventory service raises ``OdooError``
                    or ``OperationError``.
            """
            service = ctx.request_context.lifespan_context.service
            details: dict[str, Any] = {}
            if name is not None:
                details["name"] = name
            if sku is not None:
                details["sku"] = sku
            if list_price is not None:
                details["list_price"] = list_price
            if description is not None:
                details["description"] = description
            if extra_values:
                details["extra_value_fields"] = sorted(extra_values)
            target = f"product:{product_id}"
            try:
                result = await service.update_product(
                    product_id=product_id,
                    name=name,
                    sku=sku,
                    list_price=list_price,
                    description=description,
                    extra_values=extra_values,
                )
            except (OdooError, OperationError) as exc:
                audit_write(
                    "update_product",
                    target,
                    success=False,
                    details=details,
                    error=str(exc),
                )
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                audit_write(
                    "update_product",
                    target,
                    success=False,
                    details=details,
                    error=type(exc).__name__,
                )
                raise
            audit_write(
                "update_product",
                target,
                success=True,
                details=details,
            )
            return result

        @mcp.tool(annotations=_DESTRUCTIVE)
        async def adjust_stock(
            ctx: Context[AppState],
            product_id: Annotated[
                int,
                Field(
                    description=("product.product variant id (not a template id)."),
                    gt=0,
                ),
            ],
            location_id: Annotated[
                int,
                Field(
                    description="stock.location id to adjust.",
                    gt=0,
                ),
            ],
            quantity: Annotated[
                float,
                Field(
                    description=(
                        "Absolute inventory quantity to set; must be "
                        "greater than or equal to 0."
                    ),
                    ge=0,
                    allow_inf_nan=False,
                ),
            ],
            lot_id: Annotated[
                int | None,
                Field(
                    description=(
                        "Optional existing stock.lot id for tracked products."
                    ),
                    gt=0,
                ),
            ] = None,
            lot_name: Annotated[
                str | None,
                Field(
                    description=("Optional lot or serial name for tracked products.")
                ),
            ] = None,
            reason: Annotated[
                str | None,
                Field(
                    description=(
                        "Optional reason written only to the local "
                        "audit log; it is not stored in Odoo."
                    )
                ),
            ] = None,
        ) -> StockLevel:
            """Set the inventory quantity of a product at a location.

            This write tool is absent in read-only mode. It is
            intentionally multi-call and non-atomic: it may create a
            lot, create or write a quant, apply the inventory, and
            read the quant back. ``reason`` is audit-only and is never
            sent to or stored in Odoo. Untracked products reject lot
            fields; tracked products require exactly one of ``lot_id``
            or ``lot_name``; serial quantity must be 0 or 1.

            Args:
                ctx: Injected MCP context (hidden; not a tool input).
                product_id: product.product variant id (not a
                    template id).
                location_id: stock.location id to adjust.
                quantity: Absolute inventory quantity; only 0 or 1
                    for serial-tracked products.
                lot_id: Existing stock.lot id for tracked products.
                lot_name: Lot or serial name for tracked products.
                reason: Audit-only reason recorded in the local audit
                    log, never sent to Odoo.

            Returns:
                The stock level read back after applying the inventory.

            Raises:
                ToolError: If the inventory service raises ``OdooError``
                    or ``OperationError``.
            """
            service = ctx.request_context.lifespan_context.service
            details: dict[str, Any] = {
                "quantity": quantity,
                "lot_id": lot_id,
                "lot_name": lot_name,
                "reason": reason,
            }
            target = f"product:{product_id} location:{location_id}"
            try:
                result = await service.adjust_stock(
                    product_id=product_id,
                    location_id=location_id,
                    quantity=quantity,
                    lot_id=lot_id,
                    lot_name=lot_name,
                    reason=reason,
                )
            except (OdooError, OperationError) as exc:
                audit_write(
                    "adjust_stock",
                    target,
                    success=False,
                    details=details,
                    error=str(exc),
                )
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                audit_write(
                    "adjust_stock",
                    target,
                    success=False,
                    details=details,
                    error=type(exc).__name__,
                )
                raise
            audit_write(
                "adjust_stock",
                target,
                success=True,
                details=details,
            )
            return result

        @mcp.tool(annotations=_CREATE)
        async def create_transfer(
            ctx: Context[AppState],
            transfer_type: Annotated[
                Literal["incoming", "outgoing", "internal"],
                Field(
                    description=("Transfer direction: incoming, outgoing, or internal.")
                ),
            ],
            warehouse_id: Annotated[
                int,
                Field(
                    description="stock.warehouse id supplying the picking type.",
                    gt=0,
                ),
            ],
            lines: Annotated[
                list[TransferLineInput],
                Field(
                    description=(
                        "Transfer lines; at least one line is required. "
                        "Each line product_id is a product.product "
                        "variant id."
                    ),
                    min_length=1,
                ),
            ],
            source_location_id: Annotated[
                int | None,
                Field(
                    description=(
                        "Optional stock.location id overriding the "
                        "picking type default source."
                    ),
                    gt=0,
                ),
            ] = None,
            destination_location_id: Annotated[
                int | None,
                Field(
                    description=(
                        "Optional stock.location id overriding the "
                        "picking type default destination."
                    ),
                    gt=0,
                ),
            ] = None,
            origin: Annotated[
                str | None,
                Field(description="Optional origin reference for the picking."),
            ] = None,
            note: Annotated[
                str | None,
                Field(description="Optional internal note for the picking."),
            ] = None,
        ) -> TransferDetail:
            """Create a transfer and return the planned picking.

            This write tool is absent in read-only mode. Prefer ids
            over names for warehouses, locations, products, and lots.
            Untracked products reject lot fields; tracked products
            require exactly one of ``lot_id`` or ``lot_name``, serial
            quantity must be 1 per line, and duplicate lines for the
            same ``(product, lot)`` are rejected. Tracked outgoing
            and internal lines allocate against real quants in the
            source location subtree; a new inbound ``lot_name`` is
            passed to Odoo to create the lot on validation.

            Args:
                ctx: Injected MCP context (hidden; not a tool input).
                transfer_type: ``incoming``, ``outgoing``, or
                    ``internal``.
                warehouse_id: stock.warehouse id supplying the
                    picking type.
                lines: Transfer lines with product.product variant
                    ids and quantities.
                source_location_id: Optional explicit source location
                    overriding the picking type default.
                destination_location_id: Optional explicit destination
                    location overriding the picking type default.
                origin: Optional origin reference written on the
                    picking.
                note: Optional internal note written on the picking.

            Returns:
                The detailed newly created transfer.

            Raises:
                ToolError: If the inventory service raises ``OdooError``
                    or ``OperationError``.
            """
            service = ctx.request_context.lifespan_context.service
            details: dict[str, Any] = {
                "transfer_type": transfer_type,
                "warehouse_id": warehouse_id,
                "line_count": len(lines),
                "origin": origin,
            }
            failure_target = f"warehouse:{warehouse_id}"
            try:
                result = await service.create_transfer(
                    transfer_type=transfer_type,
                    warehouse_id=warehouse_id,
                    lines=lines,
                    source_location_id=source_location_id,
                    destination_location_id=destination_location_id,
                    origin=origin,
                    note=note,
                )
            except (OdooError, OperationError) as exc:
                audit_write(
                    "create_transfer",
                    failure_target,
                    success=False,
                    details=details,
                    error=str(exc),
                )
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                audit_write(
                    "create_transfer",
                    failure_target,
                    success=False,
                    details=details,
                    error=type(exc).__name__,
                )
                raise
            audit_write(
                "create_transfer",
                f"picking:{result.id}",
                success=True,
                details=details,
            )
            return result

        @mcp.tool(annotations=_DESTRUCTIVE)
        async def validate_transfer(
            ctx: Context[AppState],
            picking_id: Annotated[
                int,
                Field(
                    description="stock.picking id to validate.",
                    gt=0,
                ),
            ],
        ) -> TransferDetail:
            """Validate an assigned transfer and return its final state.

            This write tool is absent in read-only mode. Only transfers
            in the ``assigned`` state can be validated; other states
            are rejected. Prefer the picking id over a transfer name.

            Args:
                ctx: Injected MCP context (hidden; not a tool input).
                picking_id: stock.picking id to validate.

            Returns:
                The detailed transfer read back after validation.

            Raises:
                ToolError: If the inventory service raises ``OdooError``
                    or ``OperationError``.
            """
            service = ctx.request_context.lifespan_context.service
            details: dict[str, Any] = {"picking_id": picking_id}
            target = f"picking:{picking_id}"
            try:
                result = await service.validate_transfer(picking_id=picking_id)
            except (OdooError, OperationError) as exc:
                audit_write(
                    "validate_transfer",
                    target,
                    success=False,
                    details=details,
                    error=str(exc),
                )
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                audit_write(
                    "validate_transfer",
                    target,
                    success=False,
                    details=details,
                    error=type(exc).__name__,
                )
                raise
            audit_write(
                "validate_transfer",
                target,
                success=True,
                details=details,
            )
            return result
