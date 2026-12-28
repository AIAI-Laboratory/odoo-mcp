"""Fixtures for opt-in integration tests against a live Odoo 19 server."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mcp import Client
from pydantic import SecretStr

from odoo_mcp.config import Settings
from odoo_mcp.server import create_server

REQUIRED_ENV = ("ODOO_TEST_URL", "ODOO_TEST_API_KEY", "ODOO_TEST_DATABASE")


@pytest.fixture(scope="session")
def live_settings() -> Settings:
    """Build settings for the test Odoo instance, or skip when not configured."""
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        pytest.skip(
            "Integration tests require "
            + ", ".join(missing)
            + " to be set to a seeded development Odoo 19 instance"
        )
    return Settings(
        _env_file=None,
        odoo_url=os.environ["ODOO_TEST_URL"],
        odoo_api_key=SecretStr(os.environ["ODOO_TEST_API_KEY"]),
        odoo_database=os.environ["ODOO_TEST_DATABASE"],
        odoo_mcp_read_only=False,
    )


@pytest_asyncio.fixture
async def live_client(live_settings: Settings) -> AsyncIterator[Client]:
    """Yield an in-memory MCP client wired to the live Odoo server."""
    server = create_server(live_settings)
    async with Client(server) as client:
        yield client
