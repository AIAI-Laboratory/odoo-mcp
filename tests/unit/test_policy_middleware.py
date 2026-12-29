import logging
from typing import Any

from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.policy import ToolPolicyMiddleware


def make_policy_server(called, *, read_only=True):
    server = MCPServer(
        "policy-test",
        middleware=[
            ToolPolicyMiddleware(
                read_only=read_only,
                write_tools=frozenset({"create_records", "execute_action"}),
            )
        ],
    )

    @server.tool()
    async def search_records(model: str) -> str:
        called.append(("search_records", model))
        return "ok"

    @server.tool()
    async def create_records(model: str) -> str:
        called.append(("create_records", model))
        return "created"

    @server.tool()
    async def execute_action(model: str, method: str) -> str:
        called.append(("execute_action", model, method))
        return "done"

    return server


def text(result: Any) -> str:
    return "".join(c.text for c in result.content if c.type == "text")


async def test_read_only_denies_write_before_handler(caplog):
    called = []
    server = make_policy_server(called, read_only=True)
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    async with Client(server) as client:
        result = await client.call_tool("create_records", {"model": "product.product"})
    assert result.is_error is True
    assert "read-only" in text(result)
    assert called == []
    assert any(
        '"tool": "create_records"' in r.getMessage()
        and '"target": "model:product.product"' in r.getMessage()
        and '"success": false' in r.getMessage()
        for r in caplog.records
    )


async def test_allowed_read_passes_through():
    called = []
    server = make_policy_server(called)
    async with Client(server) as client:
        result = await client.call_tool("search_records", {"model": "stock.picking"})
    assert result.is_error is False
    assert called == [("search_records", "stock.picking")]


async def test_denied_model_and_non_string_model_return_tool_error():
    called = []
    server = make_policy_server(called)
    async with Client(server) as client:
        denied = await client.call_tool("search_records", {"model": "ir.model"})
        bad = await client.call_tool("search_records", {"model": 7})
    assert denied.is_error is True and "is not allowed" in text(denied)
    assert bad.is_error is True and "Model int is not allowed" in text(bad)
    assert called == []


async def test_execute_action_policy_checks_method(caplog):
    called = []
    server = make_policy_server(called, read_only=False)
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    async with Client(server) as client:
        denied = await client.call_tool(
            "execute_action", {"model": "product.product", "method": "write"}
        )
        ok = await client.call_tool(
            "execute_action",
            {"model": "product.product", "method": "action_confirm"},
        )
    assert denied.is_error is True
    assert "execute_action" in text(denied)
    assert ok.is_error is False
    assert called == [("execute_action", "product.product", "action_confirm")]
    assert any(
        '"tool": "execute_action"' in r.getMessage()
        and '"target": "model:product.product"' in r.getMessage()
        and '"success": false' in r.getMessage()
        for r in caplog.records
    )


async def test_denial_logs_warning_without_arguments(caplog):
    called = []
    server = make_policy_server(called, read_only=True)
    caplog.set_level(logging.WARNING, logger="odoo_mcp.core.policy")
    async with Client(server) as client:
        result = await client.call_tool("create_records", {"model": "ir.model"})
    assert result.is_error is True
    assert called == []
    warnings = [
        r.getMessage() for r in caplog.records if "policy denied tool" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert warnings[0].startswith("policy denied tool create_records:")
    assert "ir.model" not in warnings[0]


async def test_denied_write_uses_unknown_target_for_non_string_model(caplog):
    called = []
    server = make_policy_server(called, read_only=True)
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    async with Client(server) as client:
        result = await client.call_tool("create_records", {"model": 7})
    assert result.is_error is True
    assert called == []
    assert any(
        '"target": "unknown"' in r.getMessage()
        and '"tool": "create_records"' in r.getMessage()
        and '"success": false' in r.getMessage()
        for r in caplog.records
    )


async def test_denied_write_uses_unknown_target_for_missing_or_empty_model(caplog):
    called = []
    server = make_policy_server(called, read_only=True)
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    async with Client(server) as client:
        results = [
            await client.call_tool("create_records", {}),
            await client.call_tool("create_records", {"model": ""}),
        ]
    assert all(result.is_error is True for result in results)
    assert called == []
    targets = [
        r.getMessage()
        for r in caplog.records
        if '"tool": "create_records"' in r.getMessage()
    ]
    assert len(targets) == 2
    assert all('"target": "unknown"' in message for message in targets)
