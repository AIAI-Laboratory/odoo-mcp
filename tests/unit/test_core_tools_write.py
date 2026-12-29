import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.errors import PolicyError
from odoo_mcp.core.tools import (
    READ_TOOL_NAMES,
    WRITE_TOOL_NAMES,
    register_core_tools,
)

ALL_TOOL_NAMES = READ_TOOL_NAMES | WRITE_TOOL_NAMES


def make_server(stub, *, read_only=True, middleware=None):
    @asynccontextmanager
    async def lifespan(_server):
        yield SimpleNamespace(service=stub)

    server = MCPServer("core-test", lifespan=lifespan, middleware=middleware)
    register_core_tools(server, read_only=read_only)
    return server


async def test_writable_registers_all_eleven_tools_and_annotations():
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    server = make_server(stub, read_only=False)
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == READ_TOOL_NAMES | WRITE_TOOL_NAMES
    assert tools["create_records"].annotations.idempotent_hint is False
    assert tools["create_records"].annotations.destructive_hint is False
    assert tools["update_records"].annotations.idempotent_hint is True
    assert tools["update_records"].annotations.destructive_hint is False
    for name in ("delete_records", "execute_action"):
        assert tools[name].annotations.destructive_hint is True
        assert tools[name].annotations.idempotent_hint is False
        assert tools[name].annotations.read_only_hint is False
    for name in (
        "create_records",
        "update_records",
        "delete_records",
        "execute_action",
    ):
        assert "ctx:" not in (tools[name].description or "")
        props = tools[name].input_schema.get("properties", {})
        assert "ctx" not in props
        if "ids" in props:
            assert props["ids"]["minItems"] == 1 and props["ids"]["maxItems"] == 100
    vals = tools["create_records"].input_schema["properties"]["vals_list"]
    assert vals["minItems"] == 1 and vals["maxItems"] == 100
    assert tools["execute_action"].input_schema["required"] == ["model", "method"]


async def test_write_tools_forward_arguments():
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.create_records.return_value = [7]
    stub.update_records.return_value = True
    stub.delete_records.return_value = True
    stub.execute_action.return_value = {"ok": True}
    server = make_server(stub, read_only=False)
    async with Client(server) as client:
        assert (
            await client.call_tool(
                "create_records",
                {"model": "product.product", "vals_list": [{"name": "A"}]},
            )
        ).is_error is False
        await client.call_tool(
            "update_records",
            {"model": "product.product", "ids": [7], "vals": {"name": "B"}},
        )
        await client.call_tool(
            "delete_records",
            {"model": "product.product", "ids": [7]},
        )
        await client.call_tool(
            "execute_action",
            {
                "model": "stock.picking",
                "method": "action_confirm",
                "ids": [1],
                "params": {"force": True},
            },
        )
    stub.create_records.assert_awaited_once_with(
        model="product.product", vals_list=[{"name": "A"}]
    )
    stub.update_records.assert_awaited_once_with(
        model="product.product", ids=[7], vals={"name": "B"}
    )
    stub.delete_records.assert_awaited_once_with(model="product.product", ids=[7])
    stub.execute_action.assert_awaited_once_with(
        model="stock.picking",
        method="action_confirm",
        ids=[1],
        params={"force": True},
    )


async def test_write_audit_logs_metadata_not_values(caplog):
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.create_records.return_value = [7]
    stub.execute_action.return_value = True
    server = make_server(stub, read_only=False)
    with caplog.at_level(logging.INFO, logger="odoo_mcp.audit"):
        async with Client(server) as client:
            await client.call_tool(
                "create_records",
                {
                    "model": "product.product",
                    "vals_list": [{"name": "TOP-SECRET", "list_price": 1}],
                },
            )
            await client.call_tool(
                "execute_action",
                {
                    "model": "stock.picking",
                    "method": "action_confirm",
                    "ids": [3],
                    "params": {"note": "TOP-SECRET"},
                },
            )
    records = [r.getMessage() for r in caplog.records if r.name == "odoo_mcp.audit"]
    joined = "\n".join(records)
    assert "TOP-SECRET" not in joined
    create_record = json.loads(
        next(r for r in records if '"create_records"' in r).removeprefix("audit ")
    )
    assert create_record["target"] == "model:product.product"
    assert create_record["details"] == {
        "model": "product.product",
        "count": 1,
        "fields": ["list_price", "name"],
    }
    assert '"fields": ["list_price", "name"]' in joined
    execute_record = json.loads(
        next(r for r in records if '"execute_action"' in r).removeprefix("audit ")
    )
    assert execute_record["target"] == "model:stock.picking:action_confirm"
    assert execute_record["details"] == {
        "model": "stock.picking",
        "method": "action_confirm",
        "ids": [3],
    }


async def test_write_audit_records_failures_with_safe_target(caplog):
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.delete_records.side_effect = PolicyError("Model 'res.users' is not allowed")
    server = make_server(stub, read_only=False)
    with caplog.at_level(logging.INFO, logger="odoo_mcp.audit"):
        async with Client(server) as client:
            result = await client.call_tool(
                "delete_records", {"model": "res.users", "ids": [1]}
            )
    assert result.is_error is True
    record = json.loads(
        next(
            r.getMessage()
            for r in caplog.records
            if r.name == "odoo_mcp.audit" and '"delete_records"' in r.getMessage()
        ).removeprefix("audit ")
    )
    assert record["success"] is False
    assert record["target"] == "model:res.users"
    assert record["error"] == "Model 'res.users' is not allowed"
    assert "vals" not in record["details"]


async def test_execute_action_rejects_reserved_params_keys_before_service(caplog):
    sentinel = "TOP-SECRET-PARAM"
    for key in ("ids", "model", "method", "self"):
        stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
        server = make_server(stub, read_only=False)
        with caplog.at_level(logging.INFO, logger="odoo_mcp.audit"):
            async with Client(server) as client:
                result = await client.call_tool(
                    "execute_action",
                    {
                        "model": "stock.picking",
                        "method": "action_confirm",
                        "params": {key: sentinel},
                    },
                )
        assert result.is_error is True
        text = "".join(c.text for c in result.content if c.type == "text")
        assert key in text
        stub.execute_action.assert_not_awaited()
        records = [r.getMessage() for r in caplog.records if r.name == "odoo_mcp.audit"]
        joined = "\n".join(records)
        assert sentinel not in joined
        record = json.loads(
            next(r for r in records if '"execute_action"' in r).removeprefix("audit ")
        )
        assert record["success"] is False
        assert record["target"] == "model:stock.picking"
        assert record["details"] == {
            "model": "stock.picking",
            "method": "action_confirm",
            "ids": None,
        }


async def test_execute_action_rejects_non_mapping_context_before_service():
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    server = make_server(stub, read_only=False)
    async with Client(server) as client:
        result = await client.call_tool(
            "execute_action",
            {
                "model": "stock.picking",
                "method": "action_confirm",
                "params": {"context": ["not-a-mapping"]},
            },
        )
    assert result.is_error is True
    text = "".join(c.text for c in result.content if c.type == "text")
    assert "context" in text
    stub.execute_action.assert_not_awaited()
