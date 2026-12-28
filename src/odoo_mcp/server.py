"""MCP server factory with lifespan management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server import MCPServer

from odoo_mcp.config import Settings
from odoo_mcp.core.client import Json2Client, OdooClient
from odoo_mcp.domains.inventory.service import InventoryService
from odoo_mcp.domains.inventory.tools import register_tools
from odoo_mcp.runtime import AppState

_INSTRUCTIONS = (
    "Use the search_* and list_* tools to find record ids, "
    "then call get_* tools with those ids. "
    "Use the describe_model tool to discover the custom fields of an allowed model. "
    "Confirm with the user before any stock or data change."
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
    """Create the MCP server for the inventory domain.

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
        service = InventoryService(active)
        try:
            yield AppState(service=service)
        finally:
            if owned is not None:
                await owned.aclose()

    mcp = MCPServer(
        "odoo-mcp",
        instructions=_instructions(settings.odoo_mcp_read_only),
        lifespan=lifespan,
    )
    register_tools(mcp, read_only=settings.odoo_mcp_read_only)
    return mcp
