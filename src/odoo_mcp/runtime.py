"""Runtime state yielded by the MCP server lifespan."""

from dataclasses import dataclass

from odoo_mcp.core.service import OdooService


@dataclass(frozen=True, slots=True)
class AppState:
    """State shared with MCP tools through the request context.

    Attributes:
        service: Odoo core service used by every core tool.
    """

    service: OdooService
