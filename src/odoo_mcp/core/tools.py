"""MCP registration for generic Odoo core tools."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from odoo_mcp.core.errors import OdooError, OperationError, PolicyError
from odoo_mcp.core.policy import CORE_WRITE_TOOL_NAMES, RESERVED_ACTION_PARAM_KEYS
from odoo_mcp.core.safety import audit_write
from odoo_mcp.core.schemas import (
    DEFAULT_PAGE_SIZE,
    MAX_BATCH_SIZE,
    MAX_PAGE_SIZE,
    ModelInfo,
    Page,
    RecordRef,
)
from odoo_mcp.core.service import OdooService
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

READ_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "list_models",
        "get_model_schema",
        "search_records",
        "get_records",
        "count_records",
        "aggregate_records",
        "name_search_records",
    }
)
WRITE_TOOL_NAMES: frozenset[str] = CORE_WRITE_TOOL_NAMES


@dataclass(frozen=True, slots=True)
class _ToolAudit:
    """Audit wiring for write tools.

    Attributes:
        tool: Tool name used in audit records.
        failure_target: Audit target for failed calls.
        success_target: Callable mapping a result to the audit target
            for successful calls.
        details: Details mapping recorded for every audit record.
    """

    tool: str
    failure_target: str
    success_target: Callable[[Any], str]
    details: dict[str, Any]


def _batch_target(model: str, ids: list[int]) -> str:
    """Build the audit target for a batch of record ids.

    Args:
        model: Odoo model name.
        ids: Record identifiers.

    Returns:
        The audit target identifying the model and ids.
    """
    return f"model:{model}:ids={','.join(map(str, ids))}"


def _check_action_params(
    params: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Reject reserved client argument names inside ``execute_action`` params.

    Args:
        params: Optional named arguments forwarded to the client.

    Returns:
        The original params mapping when it contains no reserved keys.

    Raises:
        OperationError: If ``params`` contains a reserved key.
    """
    if isinstance(params, dict):
        reserved = sorted(RESERVED_ACTION_PARAM_KEYS.intersection(params))
        if reserved:
            keys = ", ".join(f"'{key}'" for key in reserved)
            raise OperationError(f"params must not contain {keys}")
        if "context" in params and not isinstance(params["context"], Mapping):
            raise OperationError("params 'context' must be a mapping")
    return params


async def run_tool_call[T](
    ctx: Context[AppState],
    call: Callable[[OdooService], Awaitable[T]],
    *,
    audit: _ToolAudit | None = None,
) -> T:
    """Run a service call, resolving the service from ``ctx``.

    Domain errors are mapped to ``ToolError``; when ``audit`` is
    provided, failures and successes are recorded with the
    per-tool audit targets.

    Args:
        ctx: Injected MCP context (hidden; not a tool input).
        call: Callable that receives the resolved service.
        audit: Optional per-tool audit wiring.

    Returns:
        The result of the awaited service call.

    Raises:
        ToolError: If the service raises ``OdooError``,
            ``OperationError``, or ``PolicyError``.
    """
    service: OdooService = ctx.request_context.lifespan_context.service
    try:
        result = await call(service)
    except (OdooError, OperationError, PolicyError) as exc:
        if audit is not None:
            audit_write(
                audit.tool,
                audit.failure_target,
                success=False,
                details=audit.details,
                error=str(exc),
            )
        raise ToolError(str(exc)) from exc
    except Exception as exc:
        if audit is not None:
            audit_write(
                audit.tool,
                audit.failure_target,
                success=False,
                details=audit.details,
                error=type(exc).__name__,
            )
        raise
    if audit is not None:
        audit_write(
            audit.tool,
            audit.success_target(result),
            success=True,
            details=audit.details,
        )
    return result


def register_core_tools(mcp: MCPServer, *, read_only: bool = True) -> None:
    """Register generic Odoo core tools on an MCP server.

    Args:
        mcp: MCP server receiving the tool registrations.
        read_only: When true, register only the read tools. When false,
            also register the write tools.
    """

    @mcp.tool(annotations=_READ)
    async def list_models(
        ctx: Context[AppState],
        query: Annotated[
            str | None,
            Field(
                description=(
                    "Optional term matched against model technical name or label."
                )
            ),
        ] = None,
        offset: Annotated[
            int,
            Field(description="Number of models to skip.", ge=0),
        ] = 0,
        limit: Annotated[
            int,
            Field(
                description="Maximum number of models to return.",
                ge=1,
                le=MAX_PAGE_SIZE,
            ),
        ] = DEFAULT_PAGE_SIZE,
    ) -> Page[ModelInfo]:
        """List Odoo models visible to the current user.

        Denied models are excluded from both items and total. Use the
        returned technical model names with other tools.

        Args:
            query: Optional term matched against model technical name
                or label.
            offset: Number of models to skip.
            limit: Maximum number of models to return.

        Returns:
            A page of model information with ``items`` and ``total``.

        Raises:
            ToolError: If the service raises ``OdooError`` or
                ``OperationError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.list_models(
                query=query,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def get_model_schema(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example product.product."),
        ],
        allfields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional field names to restrict the response; omit for "
                    "all fields."
                )
            ),
        ] = None,
        attributes: Annotated[
            list[str] | None,
            Field(description="Optional field attributes to include."),
        ] = None,
    ) -> dict[str, Any]:
        """Return field metadata for an Odoo ORM model.

        Use the returned field names when choosing ``fields``,
        ``allfields``, or ``aggregates`` values for other tools.

        Args:
            model: Odoo ORM model name, for example ``product.product``.
            allfields: Optional field names to restrict the response;
                omit for all fields.
            attributes: Optional field attributes to include.

        Returns:
            The raw ``fields_get`` mapping from Odoo.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.get_model_schema(
                model=model,
                allfields=allfields,
                attributes=attributes,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def search_records(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example product.product."),
        ],
        domain: Annotated[
            list[Any] | None,
            Field(description="Optional Odoo domain filter."),
        ] = None,
        fields: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Optional field names to return; omit for display_name. "
                    "Use ['id'] to retrieve ids only."
                )
            ),
        ] = None,
        offset: Annotated[
            int,
            Field(description="Number of records to skip.", ge=0),
        ] = 0,
        limit: Annotated[
            int,
            Field(
                description="Maximum number of records to return.",
                ge=1,
                le=MAX_PAGE_SIZE,
            ),
        ] = DEFAULT_PAGE_SIZE,
        order: Annotated[
            str | None,
            Field(description="Optional Odoo order clause."),
        ] = None,
    ) -> Page[dict[str, Any]]:
        """Search records of an Odoo ORM model with pagination.

        Args:
            model: Odoo ORM model name, for example ``product.product``.
            domain: Optional Odoo domain filter.
            fields: Optional field names to return; omit for
                ``display_name``. Use ``['id']`` to retrieve ids only.
            offset: Number of records to skip.
            limit: Maximum number of records to return.
            order: Optional Odoo order clause.

        Returns:
            A page of record dictionaries with ``items`` and ``total``.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.search_records(
                model=model,
                domain=domain,
                fields=fields,
                offset=offset,
                limit=limit,
                order=order,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def get_records(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example product.product."),
        ],
        ids: Annotated[
            list[int],
            Field(
                description="Record ids to read.",
                min_length=1,
                max_length=MAX_BATCH_SIZE,
            ),
        ],
        fields: Annotated[
            list[str] | None,
            Field(
                description=("Optional field names to return; omit for display_name.")
            ),
        ] = None,
        load: Annotated[
            str | None,
            Field(description="Optional Odoo read load mode."),
        ] = None,
    ) -> list[dict[str, Any]]:
        """Read records of an Odoo ORM model by id.

        Args:
            model: Odoo ORM model name, for example ``product.product``.
            ids: Record ids to read.
            fields: Optional field names to return; omit for
                ``display_name``.
            load: Optional Odoo read load mode.

        Returns:
            The raw read result as a list of record dictionaries.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.get_records(
                model=model,
                ids=ids,
                fields=fields,
                load=load,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def count_records(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example product.product."),
        ],
        domain: Annotated[
            list[Any] | None,
            Field(description="Optional Odoo domain filter."),
        ] = None,
        limit: Annotated[
            int | None,
            Field(description="Optional maximum count.", ge=1),
        ] = None,
    ) -> int:
        """Count records of an Odoo ORM model matching a domain.

        Args:
            model: Odoo ORM model name, for example ``product.product``.
            domain: Optional Odoo domain filter.
            limit: Optional maximum count.

        Returns:
            The matching record count.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.count_records(
                model=model,
                domain=domain,
                limit=limit,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def aggregate_records(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example stock.quant."),
        ],
        domain: Annotated[
            list[Any] | None,
            Field(description="Optional Odoo domain filter."),
        ] = None,
        groupby: Annotated[
            list[str] | None,
            Field(description="Optional group-by field names."),
        ] = None,
        aggregates: Annotated[
            list[str] | None,
            Field(description="Optional aggregate specifications."),
        ] = None,
        having: Annotated[
            list[Any] | None,
            Field(description="Optional having clauses."),
        ] = None,
        offset: Annotated[
            int,
            Field(description="Number of groups to skip.", ge=0),
        ] = 0,
        limit: Annotated[
            int,
            Field(
                description="Maximum number of groups to return.",
                ge=1,
                le=MAX_PAGE_SIZE,
            ),
        ] = DEFAULT_PAGE_SIZE,
        order: Annotated[
            str | None,
            Field(description="Optional Odoo order clause."),
        ] = None,
    ) -> list[dict[str, Any]]:
        """Aggregate records of an Odoo ORM model with grouping.

        Args:
            model: Odoo ORM model name, for example ``stock.quant``.
            domain: Optional Odoo domain filter.
            groupby: Optional group-by field names.
            aggregates: Optional aggregate specifications.
            having: Optional having clauses.
            offset: Number of groups to skip.
            limit: Maximum number of groups to return.
            order: Optional Odoo order clause.

        Returns:
            The raw ``formatted_read_group`` result as a list of
            dictionaries.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.aggregate_records(
                model=model,
                domain=domain,
                groupby=groupby,
                aggregates=aggregates,
                having=having,
                offset=offset,
                limit=limit,
                order=order,
            ),
        )

    @mcp.tool(annotations=_READ)
    async def name_search_records(
        ctx: Context[AppState],
        model: Annotated[
            str,
            Field(description="Odoo ORM model name, for example product.product."),
        ],
        name: Annotated[
            str,
            Field(description="Optional search string."),
        ] = "",
        domain: Annotated[
            list[Any] | None,
            Field(description="Optional Odoo domain filter."),
        ] = None,
        operator: Annotated[
            str,
            Field(description="Match operator, for example ilike."),
        ] = "ilike",
        limit: Annotated[
            int,
            Field(
                description="Maximum number of records to return.",
                ge=1,
                le=MAX_PAGE_SIZE,
            ),
        ] = DEFAULT_PAGE_SIZE,
    ) -> list[RecordRef]:
        """Search records of an Odoo ORM model by name.

        Args:
            model: Odoo ORM model name, for example ``product.product``.
            name: Optional search string.
            domain: Optional Odoo domain filter.
            operator: Match operator, for example ``ilike``.
            limit: Maximum number of records to return.

        Returns:
            Matching records as ``RecordRef`` values with ``id`` and
            ``name``.

        Raises:
            ToolError: If the service raises ``OdooError``,
                ``OperationError``, or ``PolicyError``.
        """
        return await run_tool_call(
            ctx,
            lambda service: service.name_search_records(
                model=model,
                name=name,
                domain=domain,
                operator=operator,
                limit=limit,
            ),
        )

    if not read_only:

        @mcp.tool(annotations=_CREATE)
        async def create_records(
            ctx: Context[AppState],
            model: Annotated[
                str,
                Field(description="Odoo ORM model name, for example product.product."),
            ],
            vals_list: Annotated[
                list[dict[str, Any]],
                Field(
                    description="Field value mappings, one per record to create.",
                    min_length=1,
                    max_length=MAX_BATCH_SIZE,
                ),
            ],
        ) -> list[int]:
            """Create one or more records of an Odoo ORM model.

            The call is recorded in a local audit log with metadata only;
            field values are never logged.

            Args:
                model: Odoo ORM model name, for example ``product.product``.
                vals_list: Field value mappings, one per record to create.

            Returns:
                The created record ids.

            Raises:
                ToolError: If the service raises ``OdooError``,
                    ``OperationError``, or ``PolicyError``.
            """
            details: dict[str, Any] = {
                "model": model,
                "count": len(vals_list),
                "fields": sorted(
                    {
                        key
                        for vals in vals_list
                        if isinstance(vals, dict)
                        for key in vals
                    }
                ),
            }
            failure_target = f"model:{model}" if isinstance(model, str) else "unknown"
            return await run_tool_call(
                ctx,
                lambda service: service.create_records(
                    model=model,
                    vals_list=vals_list,
                ),
                audit=_ToolAudit(
                    tool="create_records",
                    failure_target=failure_target,
                    success_target=lambda _result: f"model:{model}",
                    details=details,
                ),
            )

        @mcp.tool(annotations=_UPDATE)
        async def update_records(
            ctx: Context[AppState],
            model: Annotated[
                str,
                Field(description="Odoo ORM model name, for example product.product."),
            ],
            ids: Annotated[
                list[int],
                Field(
                    description="Record ids to update.",
                    min_length=1,
                    max_length=MAX_BATCH_SIZE,
                ),
            ],
            vals: Annotated[
                dict[str, Any],
                Field(description="Field values to write."),
            ],
        ) -> bool:
            """Update records of an Odoo ORM model by id.

            The call is recorded in a local audit log with metadata only;
            field values are never logged.

            Args:
                model: Odoo ORM model name, for example ``product.product``.
                ids: Record ids to update.
                vals: Field values to write.

            Returns:
                Whether Odoo reported success.

            Raises:
                ToolError: If the service raises ``OdooError``,
                    ``OperationError``, or ``PolicyError``.
            """
            details: dict[str, Any] = {
                "model": model,
                "ids": ids,
                "fields": sorted(vals) if isinstance(vals, dict) else [],
            }
            failure_target = f"model:{model}" if isinstance(model, str) else "unknown"
            return await run_tool_call(
                ctx,
                lambda service: service.update_records(
                    model=model,
                    ids=ids,
                    vals=vals,
                ),
                audit=_ToolAudit(
                    tool="update_records",
                    failure_target=failure_target,
                    success_target=lambda _result: _batch_target(model, ids),
                    details=details,
                ),
            )

        @mcp.tool(annotations=_DESTRUCTIVE)
        async def delete_records(
            ctx: Context[AppState],
            model: Annotated[
                str,
                Field(description="Odoo ORM model name, for example product.product."),
            ],
            ids: Annotated[
                list[int],
                Field(
                    description="Record ids to delete.",
                    min_length=1,
                    max_length=MAX_BATCH_SIZE,
                ),
            ],
        ) -> bool:
            """Delete records of an Odoo ORM model by id.

            The call is recorded in a local audit log with metadata only.

            Args:
                model: Odoo ORM model name, for example ``product.product``.
                ids: Record ids to delete.

            Returns:
                Whether Odoo reported success.

            Raises:
                ToolError: If the service raises ``OdooError``,
                    ``OperationError``, or ``PolicyError``.
            """
            details: dict[str, Any] = {"model": model, "ids": ids}
            failure_target = f"model:{model}" if isinstance(model, str) else "unknown"
            return await run_tool_call(
                ctx,
                lambda service: service.delete_records(
                    model=model,
                    ids=ids,
                ),
                audit=_ToolAudit(
                    tool="delete_records",
                    failure_target=failure_target,
                    success_target=lambda _result: _batch_target(model, ids),
                    details=details,
                ),
            )

        @mcp.tool(annotations=_DESTRUCTIVE)
        async def execute_action(
            ctx: Context[AppState],
            model: Annotated[
                str,
                Field(description="Odoo ORM model name, for example stock.picking."),
            ],
            method: Annotated[
                str,
                Field(
                    description=(
                        "Public model action method, for example action_confirm."
                    )
                ),
            ],
            ids: Annotated[
                list[int] | None,
                Field(
                    description="Optional record ids to target.",
                    min_length=1,
                    max_length=MAX_BATCH_SIZE,
                    json_schema_extra={
                        "minItems": 1,
                        "maxItems": MAX_BATCH_SIZE,
                    },
                ),
            ] = None,
            params: Annotated[
                dict[str, Any] | None,
                Field(description="Optional named arguments for the method."),
            ] = None,
        ) -> Any:
            """Call a public action method on an Odoo ORM model.

            Reserved CRUD and search methods and private methods are
            rejected. The call is recorded in a local audit log with
            metadata only; parameter values are never logged.

            Args:
                model: Odoo ORM model name, for example ``stock.picking``.
                method: Public model action method, for example
                    ``action_confirm``.
                ids: Optional record ids to target.
                params: Optional named arguments for the method.

            Returns:
                The raw decoded JSON-2 result.

            Raises:
                ToolError: If the service raises ``OdooError``,
                    ``OperationError``, or ``PolicyError``.
            """
            details: dict[str, Any] = {
                "model": model,
                "method": method,
                "ids": ids,
            }
            failure_target = f"model:{model}" if isinstance(model, str) else "unknown"
            return await run_tool_call(
                ctx,
                lambda service: service.execute_action(
                    model=model,
                    method=method,
                    ids=ids,
                    params=_check_action_params(params),
                ),
                audit=_ToolAudit(
                    tool="execute_action",
                    failure_target=failure_target,
                    success_target=lambda _result: f"model:{model}:{method}",
                    details=details,
                ),
            )
