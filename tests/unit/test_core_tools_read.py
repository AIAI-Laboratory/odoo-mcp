from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.schemas import Page, RecordRef
from odoo_mcp.core.tools import READ_TOOL_NAMES, register_core_tools

WRITE_TOOL_NAMES = {
    "create_records",
    "update_records",
    "delete_records",
    "execute_action",
}


def make_server(stub, *, read_only=True, middleware=None):
    @asynccontextmanager
    async def lifespan(_server):
        yield SimpleNamespace(service=stub)

    server = MCPServer("core-test", lifespan=lifespan, middleware=middleware)
    register_core_tools(server, read_only=read_only)
    return server


async def test_read_only_registers_exactly_seven_read_tools_without_ctx_leak():
    stub = SimpleNamespace(
        **{name: AsyncMock() for name in READ_TOOL_NAMES | WRITE_TOOL_NAMES}
    )
    server = make_server(stub)
    async with Client(server) as client:
        listed = await client.list_tools()
    assert {tool.name for tool in listed.tools} == READ_TOOL_NAMES
    assert len(listed.tools) == 7
    for tool in listed.tools:
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert "ctx:" not in (tool.description or "")
        assert "ctx" not in tool.input_schema.get("properties", {})


async def test_schema_bounds_for_read_tools():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    server = make_server(stub)
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    limit_schema = tools["search_records"].input_schema["properties"]["limit"]
    assert limit_schema["minimum"] == 1 and limit_schema["maximum"] == 100
    assert tools["search_records"].input_schema["properties"]["limit"]["default"] == 20
    ids_schema = tools["get_records"].input_schema["properties"]["ids"]
    assert ids_schema["minItems"] == 1 and ids_schema["maxItems"] == 100
    assert tools["aggregate_records"].input_schema["required"] == ["model"]
    assert tools["list_models"].input_schema["properties"]["limit"]["maximum"] == 100


async def test_read_tools_forward_arguments_and_return_results():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    stub.list_models.return_value = Page(items=[], total=0, limit=20, offset=0)
    stub.search_records.return_value = Page(
        items=[{"id": 1}], total=1, limit=5, offset=0
    )
    stub.name_search_records.return_value = [RecordRef(id=1, name="A")]
    server = make_server(stub)
    async with Client(server) as client:
        await client.call_tool("list_models", {"query": "stock", "limit": 5})
        await client.call_tool(
            "search_records",
            {
                "model": "product.product",
                "domain": [["id", "=", 1]],
                "fields": ["id"],
                "limit": 5,
            },
        )
        await client.call_tool(
            "get_model_schema",
            {"model": "product.product", "allfields": ["name"]},
        )
        await client.call_tool("get_records", {"model": "product.product", "ids": [1]})
        await client.call_tool("count_records", {"model": "product.product"})
        await client.call_tool(
            "aggregate_records",
            {"model": "stock.quant", "groupby": ["location_id"]},
        )
        await client.call_tool(
            "name_search_records",
            {"model": "product.product", "name": "A"},
        )
    stub.list_models.assert_awaited_once_with(query="stock", offset=0, limit=5)
    stub.search_records.assert_awaited_once_with(
        model="product.product",
        domain=[["id", "=", 1]],
        fields=["id"],
        offset=0,
        limit=5,
        order=None,
    )
    stub.get_model_schema.assert_awaited_once_with(
        model="product.product", allfields=["name"], attributes=None
    )
    stub.get_records.assert_awaited_once_with(
        model="product.product", ids=[1], fields=None, load=None
    )
    stub.count_records.assert_awaited_once_with(
        model="product.product", domain=None, limit=None
    )
    stub.aggregate_records.assert_awaited_once_with(
        model="stock.quant",
        domain=None,
        groupby=["location_id"],
        aggregates=None,
        having=None,
        offset=0,
        limit=20,
        order=None,
    )
    stub.name_search_records.assert_awaited_once_with(
        model="product.product", name="A", domain=None, operator="ilike", limit=20
    )


async def test_read_tool_errors_map_to_tool_error():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    stub.search_records.side_effect = PolicyError("Model 'ir.model' is not allowed")
    stub.count_records.side_effect = OdooServerError("boom")
    stub.list_models.side_effect = OperationError("bad")
    server = make_server(stub)
    async with Client(server) as client:
        for name, args, expected in (
            ("search_records", {"model": "ir.model"}, "is not allowed"),
            ("count_records", {"model": "product.product"}, "boom"),
            ("list_models", {}, "bad"),
        ):
            result = await client.call_tool(name, args)
            assert result.is_error is True
            assert expected in "".join(
                c.text for c in result.content if c.type == "text"
            )
