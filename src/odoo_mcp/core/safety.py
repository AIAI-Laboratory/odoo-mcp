"""Local audit logging for write tools."""

import json
import logging
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger("odoo_mcp.audit")


def audit_write(
    tool: str,
    target: str,
    *,
    success: bool,
    details: Mapping[str, Any] | None = None,
    error: str | None = None,
) -> None:
    """Emit one structured INFO audit record for a write tool invocation.

    Args:
        tool: Name of the write tool.
        target: Stable identifier of the affected record(s).
        success: Whether the operation succeeded.
        details: Optional extra context, such as an adjustment reason.
        error: Optional safe error message for failed operations.
    """
    record: dict[str, Any] = {"tool": tool, "target": target, "success": success}
    if details is not None:
        record["details"] = dict(details)
    if error is not None:
        record["error"] = error
    logger.info("audit %s", json.dumps(record, default=str, ensure_ascii=False))
