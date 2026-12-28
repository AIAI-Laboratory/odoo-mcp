"""Command line entrypoint for the odoo-mcp server."""

import logging
import sys

from pydantic import ValidationError

from odoo_mcp.config import Settings
from odoo_mcp.server import create_server


def _config_error_summary(exc: ValidationError) -> str:
    """Build a safe one-line configuration summary.

    Only field locations and messages are included; input values
    and secrets are never shown.

    Args:
        exc: The validation error raised while loading settings.

    Returns:
        A single-line summary safe to print to stderr.
    """
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"])
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def main() -> None:
    """Load settings, configure logging and run the server."""
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        print(_config_error_summary(exc), file=sys.stderr)
        raise SystemExit(2) from None
    logging.basicConfig(
        stream=sys.stderr,
        level=settings.odoo_mcp_log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    server = create_server(settings)
    if settings.odoo_mcp_transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(
            transport="streamable-http",
            host=settings.odoo_mcp_host,
            port=settings.odoo_mcp_port,
        )


if __name__ == "__main__":
    main()
