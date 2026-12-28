"""Runtime state yielded by the MCP server lifespan."""

from dataclasses import dataclass

from odoo_mcp.domains.inventory.service import InventoryService


@dataclass(frozen=True, slots=True)
class AppState:
    """State shared with MCP tools through the request context.

    Attributes:
        service: Inventory service used by every inventory tool.
    """

    service: InventoryService
