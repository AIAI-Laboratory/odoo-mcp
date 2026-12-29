"""Canonical model/method validation and fixed local security policy."""

import logging
import re
from collections.abc import Mapping, Set
from typing import Any

from mcp.server import MethodHandler, MethodMiddleware
from mcp.server.context import ServerRequestContext
from mcp.types import CallToolRequestParams, CallToolResult, Result, TextContent

from odoo_mcp.core.errors import PolicyError
from odoo_mcp.core.safety import audit_write

logger = logging.getLogger("odoo_mcp.core.policy")

DENIED_MODEL_PREFIXES: tuple[str, ...] = ("ir.", "base.", "base_import.")
DENIED_MODELS: frozenset[str] = frozenset(
    {
        "res.users",
        "res.users.apikeys",
        "res.users.log",
        "res.groups",
        "res.groups.privilege",
        "res.config.settings",
    }
)
RESERVED_ACTION_METHODS: frozenset[str] = frozenset(
    {
        "search_read",
        "search",
        "search_count",
        "read",
        "create",
        "write",
        "unlink",
        "fields_get",
        "formatted_read_group",
        "name_search",
    }
)
CORE_WRITE_TOOL_NAMES: frozenset[str] = frozenset(
    {"create_records", "update_records", "delete_records", "execute_action"}
)
RESERVED_ACTION_PARAM_KEYS: frozenset[str] = frozenset(
    {"ids", "model", "method", "self"}
)

_MODEL_RE = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)*$")
_METHOD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def is_model_denied(model: str) -> bool:
    """Return whether a model matches a denied prefix or exact name.

    Args:
        model: Odoo model name to check.

    Returns:
        True if the model is denied by policy.
    """
    return model in DENIED_MODELS or model.startswith(DENIED_MODEL_PREFIXES)


def check_model(model: Any) -> str:
    """Validate a canonical model name that is not denied by policy.

    Args:
        model: Candidate model value.

    Returns:
        The original validated model string.

    Raises:
        PolicyError: If the value is not a canonical model string or is denied.
    """
    if not isinstance(model, str):
        raise PolicyError(f"Model {type(model).__name__} is not allowed")
    if _MODEL_RE.fullmatch(model) is None or is_model_denied(model):
        raise PolicyError(f"Model '{model}' is not allowed")
    return model


def check_action_method(method: Any) -> str:
    """Validate a canonical non-reserved, non-private action method name.

    Args:
        method: Candidate method value for ``execute_action``.

    Returns:
        The original validated method string.

    Raises:
        PolicyError: If the method is invalid, private, or reserved.
    """
    if not isinstance(method, str):
        raise PolicyError(
            f"Method {type(method).__name__} is not allowed in execute_action"
        )
    if (
        _METHOD_RE.fullmatch(method) is None
        or method.startswith("_")
        or method in RESERVED_ACTION_METHODS
    ):
        raise PolicyError(f"Method '{method}' is not allowed in execute_action")
    return method


def check_tool_call(
    tool: str,
    arguments: Mapping[str, Any] | None,
    *,
    read_only: bool,
    write_tools: Set[str],
) -> None:
    """Validate a tool invocation against read-only, model, and method policy.

    Args:
        tool: Name of the MCP tool being called.
        arguments: Tool arguments mapping, if provided.
        read_only: Whether the server runs in read-only mode.
        write_tools: Tool names that are denied in read-only mode.

    Raises:
        PolicyError: If the call violates read-only, model, or action policy.
    """
    if read_only and tool in write_tools:
        raise PolicyError(f"Tool '{tool}' is not available in read-only mode")
    args = arguments or {}
    if "model" in args:
        check_model(args["model"])
    if tool == "execute_action":
        method = args.get("method")
        check_action_method(method)


class ToolPolicyMiddleware(MethodMiddleware):
    """Vet every ``tools/call`` against the fixed local security policy."""

    def __init__(self, read_only: bool, write_tools: Set[str]) -> None:
        """Store read-only mode and the set of write tool names.

        Args:
            read_only: Whether write tools are denied.
            write_tools: Names of tools that require write mode.
        """
        self._read_only = read_only
        self._write_tools = write_tools

    async def on_call_tool(
        self,
        ctx: ServerRequestContext[Any],
        params: CallToolRequestParams,
        call_next: MethodHandler[CallToolRequestParams, Result],
    ) -> Result:
        """Check policy before dispatching a tool call.

        Args:
            ctx: Server request context.
            params: Validated ``tools/call`` parameters.
            call_next: Next middleware or tool handler.

        Returns:
            The tool result, or an error result when policy denies the call.
        """
        try:
            check_tool_call(
                params.name,
                params.arguments,
                read_only=self._read_only,
                write_tools=self._write_tools,
            )
        except PolicyError as exc:
            logger.warning("policy denied tool %s: %s", params.name, exc)
            if params.name in self._write_tools:
                arguments = params.arguments or {}
                model = arguments.get("model")
                target = (
                    f"model:{model}" if isinstance(model, str) and model else "unknown"
                )
                audit_write(
                    params.name,
                    target,
                    success=False,
                    error=f"policy denied: {exc}",
                )
            return CallToolResult(
                content=[TextContent(type="text", text=str(exc))],
                is_error=True,
            )
        return await call_next(ctx, params)
