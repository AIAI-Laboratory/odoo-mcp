"""MCP server factory with lifespan management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server import MCPServer

from odoo_mcp.config import Settings
from odoo_mcp.core.client import Json2Client, OdooClient
from odoo_mcp.core.policy import CORE_WRITE_TOOL_NAMES, ToolPolicyMiddleware
from odoo_mcp.core.service import OdooService
from odoo_mcp.core.tools import register_core_tools
from odoo_mcp.runtime import AppState

_INSTRUCTIONS = (
    "Use list_models and get_model_schema to discover models and their fields. "
    "Use search_records, get_records, and count_records to read records. "
    "Confirm with the user before any data change."
)


def _instructions(read_only: bool) -> str:
    """Build model instructions for the configured mode.

    Args:
        read_only: When true, write tools are not registered.

    Returns:
        The English instruction text.
    """
    if read_only:
        suffix = (
            "Write tools are not registered in read-only mode; "
            "write access still requires Odoo permissions."
        )
    else:
        suffix = (
            "Write tools are enabled; write access still requires Odoo permissions."
        )
    return f"{_INSTRUCTIONS} {suffix}"


def create_server(
    settings: Settings,
    *,
    client: OdooClient | None = None,
) -> MCPServer:
    """Create the MCP server with generic Odoo core tools.

    Args:
        settings: Application settings.
        client: Optional injected Odoo client. When omitted, the
            lifespan creates and owns a ``Json2Client``.

    Returns:
        The configured MCP server.
    """

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[AppState]:
        owned: Json2Client | None = None
        if client is None:
            owned = Json2Client(
                str(settings.odoo_url),
                settings.odoo_api_key,
                database=settings.odoo_database,
                timeout=settings.odoo_timeout,
            )
            active: OdooClient = owned
        else:
            active = client
        service = OdooService(active)
        try:
            yield AppState(service=service)
        finally:
            if owned is not None:
                await owned.aclose()

    mcp = MCPServer(
        "odoo-mcp",
        instructions=_instructions(settings.odoo_mcp_read_only),
        lifespan=lifespan,
        middleware=[
            ToolPolicyMiddleware(
                read_only=settings.odoo_mcp_read_only,
                write_tools=CORE_WRITE_TOOL_NAMES,
            )
        ],
    )
    register_core_tools(mcp, read_only=settings.odoo_mcp_read_only)
    return mcp
