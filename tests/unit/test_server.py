"""Unit tests for the MCP server factory, lifespan and CLI entrypoint."""

import logging
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from conftest import FakeOdooClient
from mcp import Client
from pydantic import SecretStr

from odoo_mcp.__main__ import main
from odoo_mcp.config import Settings
from odoo_mcp.server import create_server

CONFIG_ENV_VARS = [
    "ODOO_URL",
    "ODOO_API_KEY",
    "ODOO_DATABASE",
    "ODOO_MCP_READ_ONLY",
    "ODOO_MCP_TRANSPORT",
    "ODOO_MCP_HOST",
    "ODOO_MCP_PORT",
    "ODOO_TIMEOUT",
    "ODOO_MCP_LOG_LEVEL",
]

READ_TOOL_NAMES = {
    "list_models",
    "get_model_schema",
    "search_records",
    "get_records",
    "count_records",
    "aggregate_records",
    "name_search_records",
}

WRITE_TOOL_NAMES = {
    "create_records",
    "update_records",
    "delete_records",
    "execute_action",
}


@pytest.fixture(autouse=True)
def clear_config_env(monkeypatch):
    """Remove all config env vars for every test in this module."""
    for name in CONFIG_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def make_settings(**overrides) -> Settings:
    """Build a Settings instance with explicit required values."""
    values: dict[str, object] = {
        "_env_file": None,
        "odoo_url": "http://localhost:8069",
        "odoo_api_key": SecretStr("test-key"),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def paper_handler(call):
    """Fake Odoo handler for product.product search calls."""
    if call.model == "product.product" and call.method == "search_count":
        return 1
    if call.model == "product.product" and call.method == "search_read":
        return [{"id": 1, "display_name": "Paper"}]
    raise AssertionError(f"unexpected call {call.model}.{call.method}")


async def test_create_server_registers_tools_by_mode():
    """Read-only mode registers 7 read tools; writable mode 11 tools."""
    settings = make_settings()
    server = create_server(settings)
    assert "list_models" in server.instructions
    assert "get_model_schema" in server.instructions
    assert "search_records" in server.instructions
    assert "get_records" in server.instructions
    assert "read-only" in server.instructions.lower()
    assert "Write tools are not registered in read-only mode" in server.instructions

    async with Client(server) as client:
        listed = await client.list_tools()
    names = {tool.name for tool in listed.tools}
    assert len(listed.tools) == 7
    assert names == READ_TOOL_NAMES
    assert not (names & WRITE_TOOL_NAMES)

    writable_settings = make_settings(odoo_mcp_read_only=False)
    writable_server = create_server(writable_settings)
    assert "write tools are enabled" in writable_server.instructions.lower()

    async with Client(writable_server) as client:
        listed_writable = await client.list_tools()
    names_writable = {tool.name for tool in listed_writable.tools}
    assert len(listed_writable.tools) == 11
    assert names_writable == READ_TOOL_NAMES | WRITE_TOOL_NAMES


async def test_create_server_uses_injected_client_for_tool_calls():
    """An injected client is used for tools and never closed."""
    fake = FakeOdooClient(paper_handler)
    fake.aclose = AsyncMock()
    settings = make_settings()
    server = create_server(settings, client=fake)

    async with Client(server) as client:
        result = await client.call_tool("search_records", {"model": "product.product"})

    assert result.is_error is False
    structured = result.structured_content
    assert structured["total"] == 1
    assert structured["items"][0]["display_name"] == "Paper"
    pairs = {(call.model, call.method) for call in fake.calls}
    assert ("product.product", "search_count") in pairs
    assert ("product.product", "search_read") in pairs
    fake.aclose.assert_not_awaited()


async def test_server_middleware_blocks_denied_execute_action():
    fake = FakeOdooClient(lambda call: (_ for _ in ()).throw(AssertionError("called")))
    settings = make_settings(odoo_mcp_read_only=False)
    server = create_server(settings, client=fake)
    async with Client(server) as client:
        denied = await client.call_tool(
            "execute_action",
            {
                "model": "product.product",
                "method": "write",
                "ids": [1],
                "params": {"vals": {"name": "X"}},
            },
        )
        denied_model = await client.call_tool("search_records", {"model": "ir.model"})
    assert denied.is_error is True
    assert "execute_action" in "".join(
        c.text for c in denied.content if c.type == "text"
    )
    assert denied_model.is_error is True
    assert fake.calls == []


async def test_create_server_constructs_and_closes_owned_json2_client(monkeypatch):
    """Without an injected client, the lifespan owns a Json2Client."""
    instances = []

    class FakeJson2Client:
        """Fake Json2Client recording constructor arguments."""

        def __init__(self, base_url, api_key, *, database=None, timeout=30.0):
            """Store constructor arguments."""
            self.base_url = base_url
            self.api_key = api_key
            self.database = database
            self.timeout = timeout
            self.aclose = AsyncMock()
            instances.append(self)

    monkeypatch.setattr("odoo_mcp.server.Json2Client", FakeJson2Client)

    settings = make_settings(odoo_database="prod", odoo_timeout=5.0)
    server = create_server(settings)

    async with Client(server):
        pass

    assert len(instances) == 1
    owned = instances[0]
    assert owned.base_url.rstrip("/") == "http://localhost:8069"
    assert owned.api_key.get_secret_value() == "test-key"
    assert owned.database == "prod"
    assert owned.timeout == 5.0
    owned.aclose.assert_awaited_once()


def test_main_configuration_error_exits_nonzero_on_stderr(
    monkeypatch, tmp_path, capsys
):
    """A missing required setting prints a safe summary and exits 2."""
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as info:
        main()
    assert info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "odoo_url" in captured.err
    assert "odoo_api_key" in captured.err
    assert "test-key" not in captured.err


def patch_main(monkeypatch, *, transport, host, port, log_level):
    """Patch Settings, create_server and logging.basicConfig for main()."""
    import odoo_mcp.__main__ as cli

    def fake_settings():
        """Return a SimpleNamespace with all settings fields."""
        return SimpleNamespace(
            odoo_url="http://localhost:8069",
            odoo_api_key=SecretStr("test-key"),
            odoo_database="prod",
            odoo_mcp_read_only=False,
            odoo_mcp_transport=transport,
            odoo_mcp_host=host,
            odoo_mcp_port=port,
            odoo_timeout=30.0,
            odoo_mcp_log_level=log_level,
        )

    fake_server = SimpleNamespace(run=Mock())
    monkeypatch.setattr(cli, "Settings", fake_settings)
    monkeypatch.setattr(cli, "create_server", lambda settings: fake_server)
    basic_config = Mock()
    monkeypatch.setattr(logging, "basicConfig", basic_config)
    return fake_server, basic_config


def test_main_configures_stderr_logging_and_dispatches_transport(monkeypatch):
    """main() configures stderr logging and dispatches the stdio transport."""
    fake_server, basic_config = patch_main(
        monkeypatch,
        transport="stdio",
        host="127.0.0.1",
        port=8000,
        log_level="INFO",
    )

    main()

    assert basic_config.call_count == 1
    kwargs = basic_config.call_args.kwargs
    assert kwargs["stream"] is sys.stderr
    assert kwargs["level"] == "INFO"
    assert kwargs["format"] == "%(asctime)s %(levelname)s %(name)s: %(message)s"
    fake_server.run.assert_called_once_with(transport="stdio")
    assert "host" not in fake_server.run.call_args.kwargs
    assert "port" not in fake_server.run.call_args.kwargs


def test_main_dispatches_streamable_http_transport(monkeypatch):
    """main() runs the streamable-http transport with host and port."""
    fake_server, basic_config = patch_main(
        monkeypatch,
        transport="streamable-http",
        host="127.0.0.1",
        port=9123,
        log_level="DEBUG",
    )

    main()

    assert basic_config.call_count == 1
    assert basic_config.call_args.kwargs["level"] == "DEBUG"
    fake_server.run.assert_called_once_with(
        transport="streamable-http",
        host="127.0.0.1",
        port=9123,
    )
