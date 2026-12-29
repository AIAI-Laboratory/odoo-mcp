"""Canonical model/method validation and fixed local security policy."""

import re
from collections.abc import Mapping, Set
from typing import Any

from odoo_mcp.core.errors import PolicyError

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
